/**
 * Chemistry Visualization & Geometric Utilities (Facade)
 * 整合周期表常量 (ChemConstants)、化合价计算 (ChemValence) 与几何渲染辅助方法
 */

const ChemUtils = {
  isDarkTheme() {
    if (document.documentElement.getAttribute('data-theme') === 'dark') return true;
    if (document.body && document.body.classList.contains('theme-dark')) return true;
    if (document.body && document.body.classList.contains('theme-light')) return false;
    return false;
  },

  getPeriodicElement(sym) {
    if (!sym || typeof sym !== 'string') return null;
    const clean = sym.trim().toLowerCase();
    const table = ChemConstants.PERIODIC_TABLE || [];
    return table.find(e => e.symbol.toLowerCase() === clean) || null;
  },

  getAtomColor(symbol, label) {
    const isDark = this.isDarkTheme();
    if (label && (label.startsWith('R') || label.startsWith('r'))) {
      return isDark ? '#ec4899' : '#db2777';
    }
    if (label && label === '_AP') {
      return isDark ? '#f97316' : '#ea580c';
    }
    if (label && label.length > 0) {
      return isDark ? '#a855f7' : '#7c3aed';
    }
    if (symbol === '*' || symbol === '_AP') {
      return isDark ? '#f97316' : '#ea580c';
    }
    const colorPair = (ChemConstants.ELEMENT_COLORS || {})[symbol];
    if (colorPair) {
      return isDark ? colorPair.dark : colorPair.light;
    }
    const pElem = this.getPeriodicElement(symbol);
    if (pElem) {
      const catColors = {
        alkali: isDark ? '#c084fc' : '#9333ea',
        alkaline_earth: isDark ? '#a855f7' : '#7c3aed',
        transition_metal: isDark ? '#f59e0b' : '#d97706',
        post_transition: isDark ? '#38bdf8' : '#0284c7',
        metalloid: isDark ? '#4ade80' : '#16a34a',
        nonmetal: isDark ? '#94a3b8' : '#334155',
        halogen: isDark ? '#34d399' : '#059669',
        noble_gas: isDark ? '#818cf8' : '#4f46e5',
        lanthanide: isDark ? '#fb7185' : '#e11d48',
        actinide: isDark ? '#f43f5e' : '#be123c',
      };
      return catColors[pElem.category] || (isDark ? '#38bdf8' : '#0284c7');
    }
    return isDark ? '#38bdf8' : '#0284c7';
  },

  getBondColor(bType = 1, isSelected = false, isHovered = false) {
    const isDark = this.isDarkTheme();
    if (isSelected) return isDark ? '#60a5fa' : '#2563eb';
    if (isHovered) return isDark ? '#93c5fd' : '#3b82f6';
    const bondTypes = ChemConstants.BOND_TYPES || {};
    const cfg = bondTypes[bType] || bondTypes[1] || { light: '#10b981', dark: '#34d399' };
    return isDark ? cfg.dark : cfg.light;
  },

  getBondName(bType = 1) {
    const bondTypes = ChemConstants.BOND_TYPES || {};
    const cfg = bondTypes[bType] || bondTypes[1];
    return cfg ? cfg.name : 'Single (1)';
  },

  dist(p1, p2) {
    const dx = p2.x - p1.x;
    const dy = p2.y - p1.y;
    return Math.hypot(dx, dy);
  },

  distToSegment(p, a, b) {
    const l2 = (b.x - a.x) ** 2 + (b.y - a.y) ** 2;
    if (l2 === 0) return this.dist(p, a);
    let t = ((p.x - a.x) * (b.x - a.x) + (p.y - a.y) * (b.y - a.y)) / l2;
    t = Math.max(0, Math.min(1, t));
    return this.dist(p, {
      x: a.x + t * (b.x - a.x),
      y: a.y + t * (b.y - a.y),
    });
  },

  calcBoundingBox(points) {
    if (!points || points.length === 0) return null;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const p of points) {
      if (p.x < minX) minX = p.x;
      if (p.x > maxX) maxX = p.x;
      if (p.y < minY) minY = p.y;
      if (p.y > maxY) maxY = p.y;
    }
    return {
      minX,
      minY,
      maxX,
      maxY,
      cx: (minX + maxX) / 2,
      cy: (minY + maxY) / 2,
      width: Math.max(maxX - minX, 10),
      height: Math.max(maxY - minY, 10),
    };
  },

  // 代理化合价与原子规范化方法
  isStandardPeriodicElement(sym) {
    return ChemValence.isStandardPeriodicElement(sym);
  },

  parseChargedElement(rawSym, defaultCharge = 0) {
    return ChemValence.parseChargedElement(rawSym, defaultCharge);
  },

  isSuperatom(sym) {
    return ChemValence.isSuperatom(sym);
  },

  normalizeAtom(atom) {
    return ChemValence.normalizeAtom(atom);
  },

  calculateRingVacancies(atoms, bonds, ringAtoms, branchNodes = []) {
    return ChemValence.calculateRingVacancies(atoms, bonds, ringAtoms, branchNodes);
  },

  findRings(atoms, bonds) {
    if (window.MolPositionVariation && typeof window.MolPositionVariation.findRings === 'function') {
      return window.MolPositionVariation.findRings(atoms, bonds);
    }
    return [];
  },

  getRingsForAtom(atomIdx, rings) {
    if (!rings || !Array.isArray(rings)) return [];
    return rings.filter(r => r.includes(atomIdx));
  },

  getCommonRings(atomIndices, rings) {
    if (!atomIndices || atomIndices.length === 0 || !rings || rings.length === 0) return [];
    return rings.filter(ring => {
      const ringSet = new Set(ring);
      return atomIndices.every(idx => ringSet.has(idx));
    });
  },

  getFusedRingSystems(rings) {
    if (!rings || !Array.isArray(rings) || rings.length === 0) return [];
    const n = rings.length;
    const ringSets = rings.map(r => new Set(r));
    const adj = Array.from({ length: n }, () => []);

    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        let shared = 0;
        for (const a of rings[i]) {
          if (ringSets[j].has(a)) {
            shared++;
            if (shared >= 2) break;
          }
        }
        if (shared >= 2) {
          adj[i].push(j);
          adj[j].push(i);
        }
      }
    }

    const visited = new Array(n).fill(false);
    const systems = [];

    for (let i = 0; i < n; i++) {
      if (visited[i]) continue;
      visited[i] = true;
      const queue = [i];
      const memberRings = [];
      const atomSet = new Set();

      while (queue.length > 0) {
        const curr = queue.shift();
        memberRings.push(rings[curr]);
        for (const a of rings[curr]) {
          atomSet.add(a);
        }
        for (const nbr of adj[curr]) {
          if (!visited[nbr]) {
            visited[nbr] = true;
            queue.push(nbr);
          }
        }
      }

      systems.push({
        rings: memberRings,
        atoms: Array.from(atomSet).sort((a, b) => a - b),
        atomSet,
        isFused: memberRings.length > 1,
      });
    }

    return systems;
  },

  getCommonRingOrFusedSystem(atomIndices, rings, preferredRingAtoms = null) {
    if (!atomIndices || atomIndices.length === 0 || !rings || rings.length === 0) return null;
    const systems = this.getFusedRingSystems(rings);

    const matchedSystem = systems.find(sys => atomIndices.every(idx => sys.atomSet.has(idx)));
    if (!matchedSystem) return null;

    const commonRings = matchedSystem.rings.filter(ring => {
      const rSet = new Set(ring);
      return atomIndices.every(idx => rSet.has(idx));
    });

    if (preferredRingAtoms && preferredRingAtoms.length > 0) {
      const prefSet = new Set(preferredRingAtoms);
      if (atomIndices.every(idx => prefSet.has(idx)) && preferredRingAtoms.every(idx => matchedSystem.atomSet.has(idx))) {
        return {
          system: matchedSystem,
          isFused: matchedSystem.isFused,
          ringAtoms: [...preferredRingAtoms].sort((a, b) => a - b),
        };
      }
    }

    if (commonRings.length > 0) {
      return {
        system: matchedSystem,
        isFused: false,
        ringAtoms: [...commonRings[0]].sort((a, b) => a - b),
      };
    }

    return {
      system: matchedSystem,
      isFused: matchedSystem.isFused,
      ringAtoms: matchedSystem.atoms,
    };
  }
};

// 继承常量字典到 ChemUtils，确保完全向后兼容
if (typeof ChemConstants !== 'undefined') {
  Object.assign(ChemUtils, ChemConstants);
}

// 全局便捷函数
function getAtomColor(symbol, label) {
  return ChemUtils.getAtomColor(symbol, label);
}

function getBondColor(bondType, isSelected, isHovered) {
  if (typeof bondType === 'boolean') {
    return ChemUtils.getBondColor(1, bondType, isSelected);
  }
  return ChemUtils.getBondColor(bondType, isSelected, isHovered);
}

if (typeof window !== 'undefined') {
  window.ChemUtils = ChemUtils;
  window.getAtomColor = getAtomColor;
  window.getBondColor = getBondColor;
}
