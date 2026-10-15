/**
 * Chemistry Valence & Atom Normalization Utilities
 * 提供离子解析、化合价空位计算与超原子规范化
 */

const ChemValence = {
  isStandardPeriodicElement(sym) {
    if (!sym || typeof sym !== 'string') return false;
    const clean = sym.trim();
    const forced = ChemConstants.FORCED_SUPERATOMS;
    if (forced && forced.has(clean)) return false;
    const std = ChemConstants.STANDARD_ELEMENTS;
    return Boolean(std && (std.has(clean) || std.has(clean.toUpperCase())));
  },

  parseChargedElement(rawSym, defaultCharge = 0) {
    if (!rawSym || typeof rawSym !== 'string') return { elem: null, charge: 0, hs: 0, isValid: false };
    const s = rawSym.trim();
    const forced = ChemConstants.FORCED_SUPERATOMS;
    if (s === '*' || s === '_AP' || (forced && forced.has(s))) return { elem: null, charge: 0, hs: 0, isValid: false };
    if (/^R\d*$/i.test(s) || /^\d+\*$/.test(s)) return { elem: null, charge: 0, hs: 0, isValid: false };

    let inner = s;
    if (inner.startsWith('[') && inner.endsWith(']')) inner = inner.slice(1, -1).trim();
    if (inner === '*' || inner === '_AP' || (forced && forced.has(inner))) return { elem: null, charge: 0, hs: 0, isValid: false };

    const m = inner.match(/^([A-Z][a-z]?)(H\d*)?([+-]\d*|\d+[+-])?$/);
    if (!m) {
      const normElem = inner.length <= 2 ? (inner.charAt(0).toUpperCase() + inner.slice(1).toLowerCase()) : inner;
      if (this.isStandardPeriodicElement(normElem)) {
        return { elem: normElem, charge: parseInt(defaultCharge) || 0, hs: 0, isValid: true };
      }
      return { elem: null, charge: 0, hs: 0, isValid: false };
    }

    const elemRaw = m[1];
    const elem = elemRaw.charAt(0).toUpperCase() + elemRaw.slice(1).toLowerCase();
    if (!this.isStandardPeriodicElement(elem)) return { elem: null, charge: 0, hs: 0, isValid: false };

    let hs = 0;
    if (m[2]) {
      const hStr = m[2].slice(1);
      hs = hStr ? parseInt(hStr, 10) : 1;
    }

    let chg = parseInt(defaultCharge) || 0;
    const chgRaw = m[3];
    if (chgRaw) {
      if (chgRaw === '+') chg = 1;
      else if (chgRaw === '-') chg = -1;
      else if (chgRaw.endsWith('+')) chg = parseInt(chgRaw.slice(0, -1), 10) || 1;
      else if (chgRaw.endsWith('-')) chg = -(parseInt(chgRaw.slice(0, -1), 10) || 1);
      else if (chgRaw.startsWith('+')) chg = parseInt(chgRaw.slice(1), 10) || 1;
      else if (chgRaw.startsWith('-')) chg = -(parseInt(chgRaw.slice(1), 10) || 1);
    }
    return { elem, charge: chg, hs, isValid: true };
  },

  isSuperatom(sym) {
    if (!sym || typeof sym !== 'string') return false;
    let clean = sym.trim();
    if (clean.startsWith('[') && clean.endsWith(']')) {
      clean = clean.slice(1, -1).trim();
    }
    if (clean === '*' || clean === '_AP') return true;
    const forced = ChemConstants.FORCED_SUPERATOMS;
    if (forced && forced.has(clean)) return true;
    if (/^R\d*$/i.test(clean)) return true;
    if (/^\d+\*$/.test(clean)) return true;

    // 检查是否为带电荷/方括号元素 (如 [O-], [N+], [NH4+], [Fe+2], O-, Fe2+)
    const parsed = this.parseChargedElement(clean);
    if (parsed.isValid) return false;

    if (/\d/.test(clean)) return true;
    if (clean.length > 2) return true;
    return !this.isStandardPeriodicElement(clean);
  },

  normalizeAtom(atom) {
    if (!atom) return atom;
    let rawSym = String(atom.symbol || 'C').trim();
    let rawLab = atom.label;
    if (typeof rawLab === 'string') rawLab = rawLab.trim();
    if (!rawLab) rawLab = null;
    let chg = parseInt(atom.charge) || 0;
    const forced = ChemConstants.FORCED_SUPERATOMS;

    // 去除超原子/标签的外围方括号 (例如 [W] -> W, [R1] -> R1)
    if (rawLab && rawLab.startsWith('[') && rawLab.endsWith(']')) {
      const inner = rawLab.slice(1, -1).trim();
      if (this.isSuperatom(inner) || (forced && forced.has(inner))) {
        rawLab = inner;
      }
    }
    if (rawSym.startsWith('[') && rawSym.endsWith(']')) {
      const inner = rawSym.slice(1, -1).trim();
      if (this.isSuperatom(inner) || (forced && forced.has(inner))) {
        rawSym = inner;
      }
    }

    if (rawLab === '*' || rawLab === '[*]' || rawLab === '_AP' || rawLab === '[_AP]' || rawLab === 'AP') {
      atom.symbol = '*';
      atom.label = '_AP';
      atom.charge = chg;
      return atom;
    }

    if (rawLab) {
      const parsedLab = this.parseChargedElement(rawLab, chg);
      if (parsedLab.isValid) {
        atom.symbol = parsedLab.elem;
        atom.label = null;
        atom.charge = parsedLab.charge;
        return atom;
      }
      atom.symbol = '*';
      atom.label = rawLab;
      atom.charge = chg;
      return atom;
    }

    if (rawSym === '*' || rawSym === '_AP') {
      atom.symbol = '*';
      atom.label = '_AP';
      atom.charge = chg;
      return atom;
    }

    const parsedSym = this.parseChargedElement(rawSym, chg);
    if (parsedSym.isValid) {
      atom.symbol = parsedSym.elem;
      atom.label = null;
      atom.charge = parsedSym.charge;
      return atom;
    }

    if (this.isSuperatom(rawSym)) {
      let normLab = rawSym;
      if (normLab.startsWith('[') && normLab.endsWith(']')) {
        normLab = normLab.slice(1, -1).trim();
      }
      if (/^\d+\*$/.test(normLab)) {
        normLab = 'R' + normLab.slice(0, -1);
      }
      atom.symbol = '*';
      atom.label = normLab;
      atom.charge = chg;
    } else {
      atom.symbol = rawSym.length <= 2 ? (rawSym.charAt(0).toUpperCase() + rawSym.slice(1).toLowerCase()) : rawSym;
      atom.label = null;
      atom.charge = chg;
    }
    return atom;
  },

  /**
   * 动态计算母环原子的化合价空位与有效候选连接位点
   */
  calculateRingVacancies(atoms, bonds, ringAtoms, branchNodes = []) {
    if (!ringAtoms || !Array.isArray(ringAtoms) || ringAtoms.length === 0) return [];
    if (!atoms || atoms.length === 0) return [];

    const branchSet = new Set(branchNodes || []);
    const ringSet = new Set(ringAtoms);
    const usedOrders = {};
    for (const r of ringAtoms) {
      usedOrders[r] = 0.0;
    }

    const normBondOrder = (bt) => {
      if (typeof bt === 'number') {
        if (bt === 2 || bt === 14) return 2.0;
        if (bt === 3) return 3.0;
        if (bt === 4) return 1.5;
        return 1.0;
      }
      const s = String(bt || '1').trim().toLowerCase();
      if (s === '2' || s === 'double') return 2.0;
      if (s === '3' || s === 'triple') return 3.0;
      if (s === '4' || s === 'aromatic') return 1.5;
      return 1.0;
    };

    const bondList = bonds || [];
    for (let i = 0; i < bondList.length; i++) {
      const b = bondList[i];
      let u, v, bt = 1;
      if (Array.isArray(b)) {
        u = parseInt(b[0]);
        v = parseInt(b[1]);
        bt = b[2];
      } else if (typeof b === 'object' && b !== null) {
        u = b.u !== undefined ? parseInt(b.u) : (b.atom1 !== undefined ? parseInt(b.atom1) : (b.source !== undefined ? parseInt(b.source) : 0));
        v = b.v !== undefined ? parseInt(b.v) : (b.atom2 !== undefined ? parseInt(b.atom2) : (b.target !== undefined ? parseInt(b.target) : 1));
        bt = b.type !== undefined ? b.type : (b.bond_type !== undefined ? b.bond_type : (b.order !== undefined ? b.order : 1));
      } else {
        continue;
      }

      if (isNaN(u) || isNaN(v)) continue;

      if (ringSet.has(u) && !branchSet.has(v)) {
        usedOrders[u] = (usedOrders[u] || 0.0) + normBondOrder(bt);
      }
      if (ringSet.has(v) && !branchSet.has(u)) {
        usedOrders[v] = (usedOrders[v] || 0.0) + normBondOrder(bt);
      }
    }

    const candidateAtoms = [];
    const valLimits = ChemConstants.VALENCE_LIMITS || {};
    for (const r of ringAtoms) {
      const a = atoms[r];
      if (!a) continue;

      let sym = String(a.symbol || 'C').trim();
      if (sym.startsWith('[') && sym.endsWith(']')) {
        sym = sym.slice(1, -1).trim();
      }
      const m = sym.match(/^([A-Za-z][a-z]?)/);
      const elem = m ? (m[1].length <= 2 ? (m[1].charAt(0).toUpperCase() + m[1].slice(1).toLowerCase()) : m[1]) : 'C';

      let chg = parseInt(a.charge) || 0;
      let baseLimit = valLimits[elem];
      if (baseLimit === undefined) {
        baseLimit = (elem === '*' || a.label) ? 4 : 0;
      }

      let limit = baseLimit;
      if (elem === 'N' || elem === 'P') {
        limit = baseLimit + chg;
      } else if (elem === 'O' || elem === 'S' || elem === 'Se') {
        limit = baseLimit + chg;
      } else if (elem === 'C') {
        limit = baseLimit - Math.abs(chg);
      }

      const used = usedOrders[r] || 0.0;
      const vacancy = limit - used;

      if (vacancy >= 0.5) {
        candidateAtoms.push(r);
      }
    }

    return candidateAtoms.sort((x, y) => x - y);
  }
};

if (typeof window !== 'undefined') {
  window.ChemValence = ChemValence;
}
