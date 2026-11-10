/**
 * MarkushReco Demo Space - Internationalization
 */
(function () {
  'use strict';

  window.MRDemo = window.MRDemo || {};

  const DICT = {
    'en': {
      'title': 'MarkushReco Space - Chemical Markush Structure Recognition',
      'owner': 'MarkushReco',
      'space_name': 'markush-ocsr',
      'status.running': 'Running',
      'status.busy': 'Busy',
      'status.error': 'Error',
      'status.checking': 'Checking...',
      'nav.app': 'App',
      'nav.api': 'API',
      'nav.workbench': 'Workbench ↗',
      'header.title': 'MarkushReco',
      'header.desc': 'End-to-end topological recognition of chemical Markush representations and core scaffolds.',
      'input.label': 'Input Image',
      'input.drop_prompt': 'Drop Image Here - or - Click to Upload',
      'input.hint': 'Supports PNG, JPG, WEBP, or Ctrl+V clipboard paste',
      'btn.clear': 'Clear',
      'btn.submit': 'Submit',
      'btn.copy': 'Copy',
      'btn.copied': 'Copied!',
      'tool.select': 'Select',
      'tool.delete': 'Del',
      'tool.apply': '＋ Apply',
      'examples.title': 'Examples',
      'out.label': 'Output',
      'tab.mol': 'Interactive Canvas',
      'tab.svg': 'Standard Markush (SVG)',
      'tab.annot': 'Detection Overlay',
      'tab.struct': 'Core Structure',
      'tab.cxsmiles': 'CXSMILES',
      'tab.json': 'Raw JSON',
      'canvas.fit': 'Fit',
      'canvas.tip': '💡 Click atom to edit label (R1, N, O...); click bond to cycle order; drag to pan; scroll to zoom.',
      'rgroups.title': 'Markush Substituents & Variations',
      'stats.atoms': 'Atoms',
      'stats.bonds': 'Bonds',
      'stats.r_groups': 'R-groups',
      'stats.latency': 'Inference',
      'empty.annot': 'Run inference or pick an example to view detections.',
      'empty.mol': 'Run inference or pick an example to view interactive molecule.',
      'empty.struct': 'Run inference or pick an example to view 2D molecular core.',
      'empty.cxsmiles': 'No CXSMILES generated yet.',
      'about.title': 'How it works & Limitations',
      'about.body': 'MarkushReco employs multi-task deep learning: YOLO-OBB detects oriented text locants and core brackets; MolScribe-Markush performs autoregressive structural formula parsing. Works best on clear high-resolution scanned patent literature.',
      'footer.api': 'Use via API',
      'footer.settings': 'Settings',
      'dialog.api_title': 'Use MarkushReco via API',
      'dialog.settings_title': 'Preferences',
      'settings.theme': 'Theme',
      'settings.theme_light': 'Light',
      'settings.theme_dark': 'Dark',
      'settings.theme_system': 'System Default',
      'settings.lang': 'Language',
      'toast.copied': 'Copied to clipboard',
      'err.format': 'Unsupported image format. Please upload PNG, JPG, WEBP, or BMP.',
      'err.size': 'File size exceeds 8MB limit.',
      'err.busy': 'Inference server is busy. Please try again shortly.',
      'input.custom_placeholder': 'Custom (e.g. CF3, R5, COOH)',
      'input.custom_title': 'Input atom or group (e.g. CF3, R5, COOH, NO2) and press Enter or click Apply',
      'btn.apply_custom_title': 'Apply custom text to selected atom',
      'btn.remove_img_title': 'Remove Image',
      'tool.select_title': 'Select / Move Atoms (Click / Marquee)',
      'tool.delete_title': 'Delete Selected Atoms/Bonds (Del / Backspace)',
      'bond.single': 'Single Bond (Hotkey 1)',
      'bond.double': 'Double Bond (Hotkey 2)',
      'bond.triple': 'Triple Bond (Hotkey 3)',
      'bond.aromatic': 'Aromatic Bond (Hotkey 4)',
      'tool.undo_title': 'Undo (Ctrl+Z)',
      'tool.redo_title': 'Redo (Ctrl+Y)',
      'canvas.zoom_out': 'Zoom Out',
      'canvas.zoom_in': 'Zoom In',
      'canvas.fit_title': 'Fit to Screen',
      'err.load_preset': 'Failed to load preset data',
      'err.copy': 'Copy failed',
      'eta.processing': 'processing',
      'toast.completed': 'Completed in',
    },
    'zh': {
      'title': 'MarkushReco Space - 化学马库什结构式识别演示',
      'owner': 'MarkushReco',
      'space_name': 'markush-ocsr',
      'status.running': '运行中',
      'status.busy': '推理中',
      'status.error': '异常',
      'status.checking': '连接中...',
      'nav.app': '演示界面',
      'nav.api': 'API 接口',
      'nav.workbench': '标注工作台 ↗',
      'header.title': 'MarkushReco',
      'header.desc': '端到端化学马库什 (Markush) 结构式拓扑识别与母核骨架解析系统。',
      'input.label': '输入图像',
      'input.drop_prompt': '拖拽图像到此 - 或 - 点击上传',
      'input.hint': '支持 PNG, JPG, WEBP 或 Ctrl+V 截图粘贴',
      'btn.clear': '清空',
      'btn.submit': '运行识别',
      'btn.copy': '复制',
      'btn.copied': '已复制',
      'tool.select': '选择',
      'tool.delete': '删除',
      'tool.apply': '＋ 应用',
      'examples.title': '典型案例 (Examples)',
      'out.label': '识别结果',
      'tab.mol': '交互式分子编辑',
      'tab.svg': '标准马库什矢量图',
      'tab.annot': '视觉检测标注',
      'tab.struct': '2D 核心母核',
      'tab.cxsmiles': '拓扑 CXSMILES',
      'tab.json': '结构化 JSON',
      'canvas.fit': '适应视图',
      'canvas.tip': '💡 点击原子可修改标签(R1, N, O...)；点击化学键切换单/双/三键；拖拽平移；滚轮缩放。',
      'rgroups.title': '马库什取代基与定位变化',
      'stats.atoms': '原子数',
      'stats.bonds': '化学键',
      'stats.r_groups': '取代基',
      'stats.latency': '推理耗时',
      'empty.annot': '提交图像或点击案例后可查看检测框标注覆盖。',
      'empty.mol': '提交图像或点击案例后可在此交互式查看与微调分子结构。',
      'empty.struct': '提交图像或点击案例后可查看母核 2D 矢量结构。',
      'empty.cxsmiles': '暂未生成拓扑 CXSMILES。',
      'about.title': '工作原理与使用说明',
      'about.body': 'MarkushReco 采用多任务深度学习：YOLO-OBB 统一检测定向文本与母核括号；MolScribe-Markush 自回归解码结构式拓扑。推荐在清晰高分辨率的专利与文献图例上运行。',
      'footer.api': 'API 接入文档',
      'footer.settings': '偏好设置',
      'dialog.api_title': 'API 接口调用指南',
      'dialog.settings_title': '偏好设置',
      'settings.theme': '外观主题',
      'settings.theme_light': '浅色',
      'settings.theme_dark': '深色',
      'settings.theme_system': '跟随系统',
      'settings.lang': '显示语言',
      'toast.copied': '已复制到剪贴板',
      'err.format': '不支持的图像格式，请上传 PNG, JPG, WEBP 或 BMP。',
      'err.size': '图像文件大小超过 8MB 限制。',
      'err.busy': 'GPU 推理队列正忙，请稍后重试。',
      'input.custom_placeholder': '自定义 (如 CF3, R5, COOH)',
      'input.custom_title': '输入原子或基团 (如 CF3, R5, COOH, NO2) 并按回车或点击应用',
      'btn.apply_custom_title': '应用自定义文本到选中原子',
      'btn.remove_img_title': '移除图像',
      'tool.select_title': '选择与移动原子 (点击 / 框选)',
      'tool.delete_title': '删除选中的原子或化学键 (Del / Backspace)',
      'bond.single': '单键 (快捷键 1)',
      'bond.double': '双键 (快捷键 2)',
      'bond.triple': '三键 (快捷键 3)',
      'bond.aromatic': '芳香键 (快捷键 4)',
      'tool.undo_title': '撤销 (Ctrl+Z)',
      'tool.redo_title': '重做 (Ctrl+Y)',
      'canvas.zoom_out': '缩小',
      'canvas.zoom_in': '放大',
      'canvas.fit_title': '自适应画布视野',
      'err.load_preset': '加载典型案例数据失败',
      'err.copy': '复制失败',
      'eta.processing': '推理中',
      'toast.completed': '识别完成，耗时',
    },
  };

  let currentLang = localStorage.getItem('mr_demo_lang');
  if (!currentLang) {
    const mainLang = localStorage.getItem('mr_lang');
    currentLang = (mainLang === 'zh-CN') ? 'zh' : 'en';
  }

  MRDemo.getLang = function () {
    return currentLang;
  };

  MRDemo.setLang = function (lang) {
    if (lang !== 'zh' && lang !== 'en') lang = 'en';
    currentLang = lang;
    localStorage.setItem('mr_demo_lang', lang);
    try {
      localStorage.setItem('mr_lang', lang === 'zh' ? 'zh-CN' : 'en-US');
    } catch (_) {}
    MRDemo.applyI18n();
    // Dispatch custom event so preset cards can refresh titles
    window.dispatchEvent(new CustomEvent('mr-demo-lang-changed', { detail: { lang } }));
  };

  MRDemo.t = function (key) {
    const dict = DICT[currentLang] || DICT['en'];
    return dict[key] || DICT['en'][key] || key;
  };

  MRDemo.applyI18n = function () {
    document.title = MRDemo.t('title');
    document.querySelectorAll('[data-i18n]').forEach((el) => {
      const key = el.dataset.i18n;
      el.textContent = MRDemo.t(key);
    });
    document.querySelectorAll('[data-i18n-placeholder]').forEach((el) => {
      el.placeholder = MRDemo.t(el.dataset.i18nPlaceholder);
    });
    document.querySelectorAll('[data-i18n-title]').forEach((el) => {
      el.title = MRDemo.t(el.dataset.i18nTitle);
    });
    document.querySelectorAll('[data-i18n-aria-label]').forEach((el) => {
      el.setAttribute('aria-label', MRDemo.t(el.dataset.i18nAriaLabel));
    });
  };
})();
