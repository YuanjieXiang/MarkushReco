import copy
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from markushreco.core.utils.geometry import box_iou
from tools.pipeline_annotator.backend.batch_items import build_mol_items, build_separator_items
from tools.pipeline_annotator.backend.confirm_guard import ConfirmationRejected, ensure_stage_produced_data
from tools.pipeline_annotator.backend.dag import DAG_DOWNSTREAM_ALL, DAGResolver
from tools.pipeline_annotator.backend.gpu_memory import smart_clean_gpu_memory
from tools.pipeline_annotator.backend.orchestrator import TaskOrchestrator
from tools.pipeline_annotator.backend.scheduler import PRIORITY_PREEMPT
from tools.pipeline_annotator.backend.schemas import StageName, StageStatus, TaskStatus
from tools.pipeline_annotator.backend.stage_merge import merge_confirm_payload

log = logging.getLogger(__name__)


class BatchExecutor:
    """High-throughput micro-batch execution (SEPARATOR / MOL), incremental re-recognition, and workflow confirmation"""

    @classmethod
    def _execute_batch_stage(
        cls,
        engine: Any,
        valid_tasks: List[Tuple[Any, int]],
        stage_name: str,
        items: List[Dict[str, Any]],
        run_batch_fn: Any,
        postprocess_fn: Any,
    ):
        if not valid_tasks:
            return

        sample_task = valid_tasks[0][0]
        sample_id = getattr(sample_task, "id", None) or (
            sample_task["id"] if hasattr(sample_task, "__getitem__") else str(sample_task)
        )
        task_info = engine.storage.get_task(sample_id)
        session_id = getattr(sample_task, "session_id", None) or (
            task_info.get("session_id") if task_info else None
        )

        with engine._running_lock:
            for (t, _) in valid_tasks:
                tid = getattr(t, "id", None) or t["id"]
                engine._running_tasks.add(f"{tid}:{stage_name}")

        try:
            with engine.gpu_scheduler.acquire(session_id, stage_name=stage_name):
                for (t, exp_ver) in valid_tasks:
                    task_id = getattr(t, "id", None) or t["id"]
                    rec = engine.storage.get_stage_record(task_id, stage_name)
                    if rec and rec.get("status") == StageStatus.CONFIRMED.value:
                        continue
                    engine.storage.update_stage_status(task_id, stage_name, StageStatus.RUNNING)
                    engine.storage.update_task_status(task_id, TaskStatus.PROCESSING, current_stage=stage_name)
                    engine.broadcast_event("stage_status", {
                        "task_id": task_id, "session_id": session_id,
                        "stage": stage_name, "status": StageStatus.RUNNING.value, "version": exp_ver,
                    })
                outputs = run_batch_fn(items)
                if len(outputs) != len(items):
                    # Unaligned results would silently leave the tail tasks in RUNNING.
                    raise RuntimeError(
                        f"batch stage {stage_name} returned {len(outputs)} results for {len(items)} inputs"
                    )

            for (t, exp_ver), output in zip(valid_tasks, outputs):
                task_id = getattr(t, "id", None) or t["id"]
                task_key = f"{task_id}:{stage_name}"
                try:
                    if not engine.storage.get_task(task_id):
                        continue
                    curr_ver = engine.storage.get_stage_run_version(task_id, stage_name)
                    rec = engine.storage.get_stage_record(task_id, stage_name)
                    if rec and rec.get("status") == StageStatus.CONFIRMED.value and curr_ver == exp_ver:
                        continue
                    if curr_ver == exp_ver:
                        engine.storage.save_stage_data(task_id, stage_name, output, is_confirmed=False)
                        postprocess_fn(task_id, exp_ver, output, session_id)
                finally:
                    with engine._running_lock:
                        engine._running_tasks.discard(task_key)

        except Exception as e:
            log.warning(f"BatchExecutor: Batch {stage_name} failed ({e}), falling back to isolated per-task execution...")
            for (t, exp_ver), item in zip(valid_tasks, items):
                task_id = getattr(t, "id", None) or t["id"]
                task_key = f"{task_id}:{stage_name}"
                try:
                    if not engine.storage.get_task(task_id):
                        continue
                    with engine.gpu_scheduler.acquire(session_id, stage_name=stage_name):
                        single_outputs = run_batch_fn([item])
                    output = single_outputs[0] if single_outputs else {}
                    curr_ver = engine.storage.get_stage_run_version(task_id, stage_name)
                    if curr_ver == exp_ver:
                        engine.storage.save_stage_data(task_id, stage_name, output, is_confirmed=False)
                        postprocess_fn(task_id, exp_ver, output, session_id)
                except Exception as item_err:
                    log.error(f"Task {task_id} failed in isolated fallback: {item_err}")
                    engine.storage.update_stage_status(task_id, stage_name, StageStatus.FAILED, error=str(item_err))
                    engine.storage.update_task_status(task_id, TaskStatus.FAILED)
                    engine.broadcast_event("stage_status", {
                        "task_id": task_id, "stage": stage_name,
                        "status": StageStatus.FAILED.value, "error": str(item_err),
                    })
                finally:
                    with engine._running_lock:
                        engine._running_tasks.discard(task_key)
        finally:
            smart_clean_gpu_memory(is_idle=engine.priority_queue.is_idle())

    @classmethod
    def run_separator_batch_sync(cls, engine: Any, valid_tasks: List[Tuple[Any, int]]):
        if not valid_tasks:
            return
        items, runnable = build_separator_items(engine, valid_tasks)
        if not runnable:
            return

        def _post(task_id: str, exp_ver: int, output: dict, session_id: str):
            engine.storage.update_stage_status(task_id, StageName.SEPARATOR.value, StageStatus.AWAITING_REVIEW)
            engine.storage.update_task_status(task_id, TaskStatus.AWAITING_REVIEW, current_stage=StageName.SEPARATOR.value)
            has_boxes = bool(output.get("boxes"))
            if not has_boxes:
                engine.storage.set_task_archived(task_id, True)
                engine.broadcast_event("task_archived", {"task_id": task_id, "session_id": session_id, "is_archived": True})
            engine.broadcast_event("stage_status", {
                "task_id": task_id, "stage": StageName.SEPARATOR.value,
                "status": StageStatus.AWAITING_REVIEW.value, "version": exp_ver,
            })
            if has_boxes:
                DAGResolver.schedule_downstream_in_background_mode(engine, task_id, StageName.SEPARATOR.value)
            DAGResolver.feed_next_downstream_tasks(engine, session_id)

        cls._execute_batch_stage(engine, runnable, StageName.SEPARATOR.value, items, engine.runner.run_separator_batch, _post)

    @classmethod
    def run_mol_batch_sync(cls, engine: Any, valid_tasks: List[Tuple[Any, int]]):
        if not valid_tasks:
            return
        items, runnable = build_mol_items(engine, valid_tasks)
        if not runnable:
            return

        def _post(task_id: str, exp_ver: int, output: dict, session_id: str):
            mols = output.get("molecules", [])
            if mols and all(not m.get("atoms") for m in mols):
                err = "OCSR scaffold extraction failed: no chemical atoms recognized across all slices (brackets alone are not valid molecules)"
                engine.storage.update_stage_status(task_id, StageName.MOL.value, StageStatus.FAILED)
                engine.storage.update_task_status(task_id, TaskStatus.FAILED)
                engine.broadcast_event("stage_status", {
                    "task_id": task_id, "stage": StageName.MOL.value,
                    "status": StageStatus.FAILED.value, "error": err, "version": exp_ver,
                })
            else:
                engine.storage.update_stage_status(task_id, StageName.MOL.value, StageStatus.AWAITING_REVIEW)
                engine.storage.update_task_status(task_id, TaskStatus.AWAITING_REVIEW, current_stage=StageName.MOL.value)
                engine.broadcast_event("stage_status", {
                    "task_id": task_id, "stage": StageName.MOL.value,
                    "status": StageStatus.AWAITING_REVIEW.value, "version": exp_ver,
                })
                DAGResolver.schedule_downstream_in_background_mode(engine, task_id, StageName.MOL.value)
                DAGResolver.feed_next_downstream_tasks(engine, session_id)

        cls._execute_batch_stage(engine, runnable, StageName.MOL.value, items, engine.runner.run_mol_batch, _post)

    @staticmethod
    def _calc_bbox_iou(b1: List[float], b2: List[float]) -> float:
        return box_iou(b1, b2)

    @staticmethod
    def re_recognize_separator(engine: Any, task_id: str, boxes: List[dict]) -> Dict[str, Any]:
        task = engine.storage.get_task(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        task_dir = Path(task["task_dir"])
        image_path = task["image_path"]
        session_id = task.get("session_id", "")

        old_sep = engine.storage.load_stage_data(task_id, StageName.SEPARATOR.value, prefer_confirmed=True) or {}
        old_boxes = old_sep.get("boxes", [])
        old_mol = engine.storage.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=True) or {}
        old_molecules = old_mol.get("molecules", [])

        raw_meta = [
            {
                "is_dirty": bool(b.get("is_dirty")),
                "force_re_recognize": bool(b.get("force_re_recognize")),
                "category": b.get("category"),
                "locked": b.get("locked"),
            }
            for b in (boxes or [])
        ]

        regen_result = None
        if hasattr(engine.separator_adapter, "regenerate_crops"):
            regen_result = engine.separator_adapter.regenerate_crops(image_path, task_dir, boxes)
        if regen_result and regen_result.get("boxes") is not None:
            boxes = regen_result["boxes"]
            for idx, b in enumerate(boxes):
                if idx < len(raw_meta):
                    meta = raw_meta[idx]
                    if meta["is_dirty"]:
                        b["is_dirty"] = True
                    if meta["force_re_recognize"]:
                        b["force_re_recognize"] = True
                    if meta["category"] is not None and "category" not in b:
                        b["category"] = meta["category"]
                    if meta["locked"] is not None and "locked" not in b:
                        b["locked"] = meta["locked"]

        mol_boxes = [
            copy.deepcopy(b)
            for b in (boxes or [])
            if (b.get("category") or "molecule") in ("molecule", "mol")
        ]
        has_dirty_or_forced = any(
            b.get("is_dirty") or b.get("force_re_recognize") for b in mol_boxes
        )

        for b in (boxes or []):
            b.pop("is_dirty", None)
            b.pop("force_re_recognize", None)

        data = {"boxes": boxes, "is_confirmed": True, "image_path": image_path}
        engine.storage.save_stage_data(task_id, StageName.SEPARATOR.value, data, is_confirmed=True)
        engine.storage.set_task_archived(task_id, not bool(boxes))
        engine.storage.update_stage_status(task_id, StageName.SEPARATOR.value, StageStatus.CONFIRMED, is_modified=True)

        session = engine.storage.get_session(session_id)
        active_stages = session.active_stages if session else []
        engine.broadcast_event("stage_status", {
            "task_id": task_id, "stage": StageName.SEPARATOR.value,
            "status": StageStatus.CONFIRMED.value, "is_modified": True,
        })

        if active_stages and StageName.MOL.value not in active_stages:
            return {"status": "ok", "task_id": task_id}

        if old_molecules or (mol_boxes and has_dirty_or_forced):
            kept_molecules_map: Dict[int, dict] = {}
            diff_boxes: List[Tuple[int, dict]] = []

            for new_idx, nb in enumerate(mol_boxes):
                nb_bbox = nb.get("bbox", [])
                is_forced = bool(nb.get("is_dirty") or nb.get("force_re_recognize"))

                best_ob, best_ob_iou = None, 0.0
                for ob in old_boxes:
                    iou = BatchExecutor._calc_bbox_iou(nb_bbox, ob.get("bbox", []))
                    if iou > best_ob_iou:
                        best_ob_iou, best_ob = iou, ob

                best_mol, best_mol_iou = None, 0.0
                for m in old_molecules:
                    iou = BatchExecutor._calc_bbox_iou(nb_bbox, m.get("bbox", []))
                    if iou > best_mol_iou:
                        best_mol_iou, best_mol = iou, m

                if (
                    not is_forced
                    and best_ob is not None
                    and best_ob_iou > 0.85
                    and best_mol is not None
                    and best_mol_iou > 0.85
                ):
                    pres_mol = copy.deepcopy(best_mol)
                    pres_mol["mol_id"] = nb.get("label") or pres_mol.get("mol_id") or f"MOL_{new_idx:02d}"
                    pres_mol["bbox"] = nb_bbox
                    pres_mol["crop_path"] = nb.get("crop_path", pres_mol.get("crop_path"))
                    pres_mol.pop("is_dirty", None)
                    pres_mol.pop("force_re_recognize", None)
                    kept_molecules_map[new_idx] = pres_mol
                else:
                    clean_nb = copy.deepcopy(nb)
                    clean_nb.pop("is_dirty", None)
                    clean_nb.pop("force_re_recognize", None)
                    diff_boxes.append((new_idx, clean_nb))

            newly_recognized_map: Dict[int, dict] = {}
            if diff_boxes:
                diff_boxes_list = [b for _, b in diff_boxes]
                try:
                    with engine.gpu_scheduler.acquire(session_id, stage_name=StageName.MOL.value):
                        mol_adapter = getattr(engine, "mol_adapter", None) or getattr(
                            getattr(engine, "runner", None), "mol_adapter", None
                        )
                        diff_res = mol_adapter.run(task_dir, {"boxes": diff_boxes_list, "image_path": image_path})
                        for (orig_idx, _), new_mol in zip(diff_boxes, diff_res.get("molecules", [])):
                            new_mol.pop("is_dirty", None)
                            new_mol.pop("force_re_recognize", None)
                            newly_recognized_map[orig_idx] = new_mol
                except Exception as e:
                    log.error(f"Incremental mol recognition error: {e}", exc_info=True)

            merged_molecules = []
            for i in range(len(mol_boxes)):
                if i in kept_molecules_map:
                    merged_molecules.append(kept_molecules_map[i])
                elif i in newly_recognized_map:
                    merged_molecules.append(newly_recognized_map[i])

            merged_data = {
                "molecules": merged_molecules,
                "is_confirmed": False,
                "image_path": image_path,
                "has_scaffold": any(m.get("is_scaffold") or m.get("role") == "scaffold" for m in merged_molecules),
            }
            engine.storage.invalidate_stage(task_id, StageName.MOL.value, clear_confirmed=True, clear_raw=False)
            engine.storage.save_stage_data(task_id, StageName.MOL.value, merged_data, is_confirmed=False)
            engine.storage.update_stage_status(task_id, StageName.MOL.value, StageStatus.AWAITING_REVIEW, is_modified=True)
            TaskOrchestrator.sync_mol_doc_relations(engine, task_id, active_stages)
            engine.broadcast_event("stage_status", {
                "task_id": task_id, "stage": StageName.MOL.value,
                "status": StageStatus.AWAITING_REVIEW.value, "is_modified": True,
            })
            return {
                "status": "ok",
                "task_id": task_id,
                "stage": StageName.MOL.value,
                "molecules": merged_molecules,
                "re_recognized_count": len(diff_boxes),
            }

        engine.invalidate_downstream(task_id, StageName.SEPARATOR.value, active_stages)
        TaskOrchestrator.unlock_after_separator(
            engine, task_id, active_stages, priority=PRIORITY_PREEMPT, force=True
        )
        return engine.get_queue_status(task_id, StageName.MOL.value)

    @staticmethod
    def confirm_stage(engine: Any, task_id: str, stage_name: str, modified_data: Optional[dict] = None):
        task = engine.storage.get_task(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")

        task_dir = Path(task["task_dir"])
        image_path = task["image_path"]
        session = engine.storage.get_session(task["session_id"])
        active_stages = session.active_stages if session else []

        if modified_data is not None:
            # Confirming a stage that is still running makes engine._run_stage_sync drop the
            # freshly computed output (it skips saving once the record is CONFIRMED), so the
            # page keeps the workbench view and silently loses the inference.
            record = engine.storage.get_stage_record(task_id, stage_name) or {}
            if str(record.get("status") or "") == StageStatus.RUNNING.value:
                raise ConfirmationRejected(
                    f"{stage_name} is still running for task {task_id}; saving now would discard the "
                    "inference result. Wait for the stage to finish, then review it."
                )
            # The workbench view of an unrun doc stage is built from molecule boxes;
            # confirming that view would freeze "done" onto a stage that never ran.
            ensure_stage_produced_data(engine, task_id, stage_name, modified_data)

        recalc_compound = True
        if isinstance(modified_data, dict) and "recalc_compound" in modified_data:
            recalc_compound = bool(modified_data.pop("recalc_compound"))

        is_modified = modified_data is not None
        if is_modified:
            if stage_name == StageName.SEPARATOR.value:
                if hasattr(engine.separator_adapter, "regenerate_crops"):
                    boxes = modified_data.get("boxes", [])
                    engine.separator_adapter.regenerate_crops(image_path, task_dir, boxes)
            elif stage_name not in (StageName.MOL.value, StageName.DOC.value, StageName.DOC_OCR.value):
                engine.invalidate_downstream(task_id, stage_name, active_stages)

        data_to_save = modified_data
        if data_to_save is None:
            data_to_save = engine.storage.load_stage_data(task_id, stage_name, prefer_confirmed=False) or {}
        else:
            # The editor posts only the list it owns; merge so the stage keeps the
            # rest of what it produced (image_path, doc_pipeline, full_text, ...).
            existing = engine.storage.load_stage_data(task_id, stage_name, prefer_confirmed=False) or {}
            data_to_save = merge_confirm_payload(stage_name, existing, data_to_save)

        data_to_save["is_confirmed"] = True
        engine.storage.save_stage_data(task_id, stage_name, data_to_save, is_confirmed=True)
        if stage_name == StageName.DOC.value and is_modified:
            engine.storage.save_stage_data(task_id, stage_name, data_to_save, is_confirmed=False)

        if not recalc_compound and stage_name in (
            StageName.SEPARATOR.value, StageName.MOL.value, StageName.DOC.value, StageName.DOC_OCR.value
        ):
            if StageName.COMPOUND.value in active_stages:
                engine.storage.update_stage_status(task_id, StageName.COMPOUND.value, StageStatus.INVALIDATED)
            engine.storage.update_stage_status(task_id, stage_name, StageStatus.CONFIRMED, is_modified=is_modified)
            engine.broadcast_event("stage_status", {
                "task_id": task_id, "stage": stage_name,
                "status": StageStatus.CONFIRMED.value, "is_modified": is_modified,
            })
            return

        def _sync_and_precalc():
            if stage_name in (StageName.SEPARATOR.value, StageName.MOL.value) and is_modified:
                TaskOrchestrator.sync_mol_doc_relations(engine, task_id, active_stages)
                doc_rec = engine.storage.get_stage_record(task_id, StageName.DOC.value)
                if doc_rec and doc_rec.get("confirmed_data_path"):
                    synced_doc = engine.storage.load_stage_data(task_id, StageName.DOC.value, prefer_confirmed=False)
                    # Only re-confirm data the document stage actually produced; a doc
                    # record with run_version 0 holds a synthesised workbench view.
                    if synced_doc and int(doc_rec.get("run_version") or 0) > 0 and synced_doc.get("doc_pipeline"):
                        synced_doc["is_confirmed"] = True
                        engine.storage.save_stage_data(task_id, StageName.DOC.value, synced_doc, is_confirmed=True)
            if stage_name in (StageName.MOL.value, StageName.DOC.value, StageName.DOC_OCR.value) and is_modified:
                TaskOrchestrator.update_compound_silently(engine, task_id, active_stages)
            DAGResolver.unlock_downstream_stages(engine, task_id, stage_name, active_stages)

        if stage_name == StageName.SEPARATOR.value and (data_to_save.get("boxes") or []):
            if bool(task.get("is_archived")):
                engine.storage.set_task_archived(task_id, False)
                engine.broadcast_event(
                    "task_archived", {"task_id": task_id, "session_id": task["session_id"], "is_archived": False}
                )
        engine.storage.update_stage_status(task_id, stage_name, StageStatus.CONFIRMED, is_modified=is_modified)
        engine.broadcast_event("stage_status", {
            "task_id": task_id, "stage": stage_name,
            "status": StageStatus.CONFIRMED.value, "is_modified": is_modified,
        })
        if stage_name == StageName.COMPOUND.value and hasattr(engine.storage, "cleanup_task_cache"):
            try:
                engine.storage.cleanup_task_cache(task_id)
            except Exception as ce:
                log.debug(f"BatchExecutor: Post-review cleanup skipped: {ce}")
        if hasattr(engine, "submit_cpu_bg") and not engine.priority_queue.is_idle():
            engine.submit_cpu_bg(_sync_and_precalc)
        else:
            _sync_and_precalc()

    @staticmethod
    def skip_stage(engine: Any, task_id: str, stage_name: str):
        task = engine.storage.get_task(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")

        session = engine.storage.get_session(task["session_id"])
        active_stages = session.active_stages if session else []
        fallback_data = engine.runner.get_fallback_data(stage_name, task)

        engine.storage.save_stage_data(task_id, stage_name, fallback_data, is_confirmed=True)
        engine.storage.update_stage_status(task_id, stage_name, StageStatus.SKIPPED)
        engine.broadcast_event(
            "stage_status",
            {"task_id": task_id, "stage": stage_name, "status": StageStatus.SKIPPED.value},
        )
        log.info(f"Engine: Task {task_id} stage {stage_name} skipped.")
        DAGResolver.unlock_downstream_stages(engine, task_id, stage_name, active_stages)

    @staticmethod
    def invalidate_downstream(engine: Any, task_id: str, upstream_stage: str, active_stages: List[str]):
        for stage in DAG_DOWNSTREAM_ALL.get(upstream_stage, []):
            if stage in active_stages:
                engine.storage.bump_stage_run_version(task_id, stage)
                rec = engine.storage.get_stage_record(task_id, stage)
                if rec and rec["status"] not in (StageStatus.PENDING.value, StageStatus.SKIPPED.value):
                    engine.storage.invalidate_stage(task_id, stage, clear_confirmed=True, clear_raw=False)
                    engine.broadcast_event("stage_status", {
                        "task_id": task_id, "stage": stage,
                        "status": StageStatus.INVALIDATED.value,
                        "reason": f"Upstream stage '{upstream_stage}' modified",
                    })

    @staticmethod
    def retry_stage(engine: Any, task_id: str, stage_name: str):
        task = engine.storage.get_task(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")

        session = engine.storage.get_session(task["session_id"])
        active_stages = session.active_stages if session else []
        engine.storage.bump_stage_run_version(task_id, stage_name)
        engine.storage.invalidate_stage(task_id, stage_name, clear_confirmed=True, clear_raw=False)
        engine.invalidate_downstream(task_id, stage_name, active_stages)
        engine.schedule_stage(task_id, stage_name, priority=PRIORITY_PREEMPT, force=True, bump_version=False)

    @staticmethod
    def _fast_update_mol_downstream(engine: Any, task_id: str, mol_data: dict, active_stages: List[str]):
        TaskOrchestrator.sync_mol_doc_relations(engine, task_id, active_stages)
