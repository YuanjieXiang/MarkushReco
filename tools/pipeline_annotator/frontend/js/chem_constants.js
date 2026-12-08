/**
 * Chemistry Visualization Constants & Dictionaries
 * Periodic table, superatoms, protecting groups, Markush fragments, and chemical color palettes.
 */

const ChemConstants = {
  // 118 elements periodic table (atomic number, symbol, name, English name, category, period, group)
  PERIODIC_TABLE: [
    { number: 1, symbol: 'H', name: '氢', en: 'Hydrogen', category: 'nonmetal', period: 1, group: 1 }, { number: 2, symbol: 'He', name: '氦', en: 'Helium', category: 'noble_gas', period: 1, group: 18 },
    { number: 3, symbol: 'Li', name: '锂', en: 'Lithium', category: 'alkali', period: 2, group: 1 }, { number: 4, symbol: 'Be', name: '铍', en: 'Beryllium', category: 'alkaline_earth', period: 2, group: 2 },
    { number: 5, symbol: 'B', name: '硼', en: 'Boron', category: 'metalloid', period: 2, group: 13 }, { number: 6, symbol: 'C', name: '碳', en: 'Carbon', category: 'nonmetal', period: 2, group: 14 },
    { number: 7, symbol: 'N', name: '氮', en: 'Nitrogen', category: 'nonmetal', period: 2, group: 15 }, { number: 8, symbol: 'O', name: '氧', en: 'Oxygen', category: 'nonmetal', period: 2, group: 16 },
    { number: 9, symbol: 'F', name: '氟', en: 'Fluorine', category: 'halogen', period: 2, group: 17 }, { number: 10, symbol: 'Ne', name: '氖', en: 'Neon', category: 'noble_gas', period: 2, group: 18 },
    { number: 11, symbol: 'Na', name: '钠', en: 'Sodium', category: 'alkali', period: 3, group: 1 }, { number: 12, symbol: 'Mg', name: '镁', en: 'Magnesium', category: 'alkaline_earth', period: 3, group: 2 },
    { number: 13, symbol: 'Al', name: '铝', en: 'Aluminium', category: 'post_transition', period: 3, group: 13 }, { number: 14, symbol: 'Si', name: '硅', en: 'Silicon', category: 'metalloid', period: 3, group: 14 },
    { number: 15, symbol: 'P', name: '磷', en: 'Phosphorus', category: 'nonmetal', period: 3, group: 15 }, { number: 16, symbol: 'S', name: '硫', en: 'Sulfur', category: 'nonmetal', period: 3, group: 16 },
    { number: 17, symbol: 'Cl', name: '氯', en: 'Chlorine', category: 'halogen', period: 3, group: 17 }, { number: 18, symbol: 'Ar', name: '氩', en: 'Argon', category: 'noble_gas', period: 3, group: 18 },
    { number: 19, symbol: 'K', name: '钾', en: 'Potassium', category: 'alkali', period: 4, group: 1 }, { number: 20, symbol: 'Ca', name: '钙', en: 'Calcium', category: 'alkaline_earth', period: 4, group: 2 },
    { number: 21, symbol: 'Sc', name: '钪', en: 'Scandium', category: 'transition_metal', period: 4, group: 3 }, { number: 22, symbol: 'Ti', name: '钛', en: 'Titanium', category: 'transition_metal', period: 4, group: 4 },
    { number: 23, symbol: 'V', name: '钒', en: 'Vanadium', category: 'transition_metal', period: 4, group: 5 }, { number: 24, symbol: 'Cr', name: '铬', en: 'Chromium', category: 'transition_metal', period: 4, group: 6 },
    { number: 25, symbol: 'Mn', name: '锰', en: 'Manganese', category: 'transition_metal', period: 4, group: 7 }, { number: 26, symbol: 'Fe', name: '铁', en: 'Iron', category: 'transition_metal', period: 4, group: 8 },
    { number: 27, symbol: 'Co', name: '钴', en: 'Cobalt', category: 'transition_metal', period: 4, group: 9 }, { number: 28, symbol: 'Ni', name: '镍', en: 'Nickel', category: 'transition_metal', period: 4, group: 10 },
    { number: 29, symbol: 'Cu', name: '铜', en: 'Copper', category: 'transition_metal', period: 4, group: 11 }, { number: 30, symbol: 'Zn', name: '锌', en: 'Zinc', category: 'transition_metal', period: 4, group: 12 },
    { number: 31, symbol: 'Ga', name: '镓', en: 'Gallium', category: 'post_transition', period: 4, group: 13 }, { number: 32, symbol: 'Ge', name: '锗', en: 'Germanium', category: 'metalloid', period: 4, group: 14 },
    { number: 33, symbol: 'As', name: '砷', en: 'Arsenic', category: 'metalloid', period: 4, group: 15 }, { number: 34, symbol: 'Se', name: '硒', en: 'Selenium', category: 'nonmetal', period: 4, group: 16 },
    { number: 35, symbol: 'Br', name: '溴', en: 'Bromine', category: 'halogen', period: 4, group: 17 }, { number: 36, symbol: 'Kr', name: '氪', en: 'Krypton', category: 'noble_gas', period: 4, group: 18 },
    { number: 37, symbol: 'Rb', name: '铷', en: 'Rubidium', category: 'alkali', period: 5, group: 1 }, { number: 38, symbol: 'Sr', name: '锶', en: 'Strontium', category: 'alkaline_earth', period: 5, group: 2 },
    { number: 39, symbol: 'Y', name: '钇', en: 'Yttrium', category: 'transition_metal', period: 5, group: 3 }, { number: 40, symbol: 'Zr', name: '锆', en: 'Zirconium', category: 'transition_metal', period: 5, group: 4 },
    { number: 41, symbol: 'Nb', name: '铌', en: 'Niobium', category: 'transition_metal', period: 5, group: 5 }, { number: 42, symbol: 'Mo', name: '钼', en: 'Molybdenum', category: 'transition_metal', period: 5, group: 6 },
    { number: 43, symbol: 'Tc', name: '锝', en: 'Technetium', category: 'transition_metal', period: 5, group: 7 }, { number: 44, symbol: 'Ru', name: '钌', en: 'Ruthenium', category: 'transition_metal', period: 5, group: 8 },
    { number: 45, symbol: 'Rh', name: '铑', en: 'Rhodium', category: 'transition_metal', period: 5, group: 9 }, { number: 46, symbol: 'Pd', name: '钯', en: 'Palladium', category: 'transition_metal', period: 5, group: 10 },
    { number: 47, symbol: 'Ag', name: '银', en: 'Silver', category: 'transition_metal', period: 5, group: 11 }, { number: 48, symbol: 'Cd', name: '镉', en: 'Cadmium', category: 'transition_metal', period: 5, group: 12 },
    { number: 49, symbol: 'In', name: '铟', en: 'Indium', category: 'post_transition', period: 5, group: 13 }, { number: 50, symbol: 'Sn', name: '锡', en: 'Tin', category: 'post_transition', period: 5, group: 14 },
    { number: 51, symbol: 'Sb', name: '锑', en: 'Antimony', category: 'metalloid', period: 5, group: 15 }, { number: 52, symbol: 'Te', name: '碲', en: 'Tellurium', category: 'metalloid', period: 5, group: 16 },
    { number: 53, symbol: 'I', name: '碘', en: 'Iodine', category: 'halogen', period: 5, group: 17 }, { number: 54, symbol: 'Xe', name: '氙', en: 'Xenon', category: 'noble_gas', period: 5, group: 18 },
    { number: 55, symbol: 'Cs', name: '铯', en: 'Caesium', category: 'alkali', period: 6, group: 1 }, { number: 56, symbol: 'Ba', name: '钡', en: 'Barium', category: 'alkaline_earth', period: 6, group: 2 },
    { number: 57, symbol: 'La', name: '镧', en: 'Lanthanum', category: 'lanthanide', period: 6, group: 3 }, { number: 58, symbol: 'Ce', name: '铈', en: 'Cerium', category: 'lanthanide', period: 6, group: 3 },
    { number: 59, symbol: 'Pr', name: '镨', en: 'Praseodymium', category: 'lanthanide', period: 6, group: 3 }, { number: 60, symbol: 'Nd', name: '钕', en: 'Neodymium', category: 'lanthanide', period: 6, group: 3 },
    { number: 61, symbol: 'Pm', name: 'Pm', en: 'Promethium', category: 'lanthanide', period: 6, group: 3 }, { number: 62, symbol: 'Sm', name: '钐', en: 'Samarium', category: 'lanthanide', period: 6, group: 3 },
    { number: 63, symbol: 'Eu', name: '铕', en: 'Europium', category: 'lanthanide', period: 6, group: 3 }, { number: 64, symbol: 'Gd', name: 'Gd', en: 'Gadolinium', category: 'lanthanide', period: 6, group: 3 },
    { number: 65, symbol: 'Tb', name: '铽', en: 'Terbium', category: 'lanthanide', period: 6, group: 3 }, { number: 66, symbol: 'Dy', name: 'Dy', en: 'Dysprosium', category: 'lanthanide', period: 6, group: 3 },
    { number: 67, symbol: 'Ho', name: '钬', en: 'Holmium', category: 'lanthanide', period: 6, group: 3 }, { number: 68, symbol: 'Er', name: '铒', en: 'Erbium', category: 'lanthanide', period: 6, group: 3 },
    { number: 69, symbol: 'Tm', name: '铥', en: 'Thulium', category: 'lanthanide', period: 6, group: 3 }, { number: 70, symbol: 'Yb', name: '镱', en: 'Ytterbium', category: 'lanthanide', period: 6, group: 3 },
    { number: 71, symbol: 'Lu', name: '镥', en: 'Lutetium', category: 'lanthanide', period: 6, group: 3 }, { number: 72, symbol: 'Hf', name: '铪', en: 'Hafnium', category: 'transition_metal', period: 6, group: 4 },
    { number: 73, symbol: 'Ta', name: '钽', en: 'Tantalum', category: 'transition_metal', period: 6, group: 5 }, { number: 74, symbol: 'W', name: '钨', en: 'Tungsten', category: 'transition_metal', period: 6, group: 6 },
    { number: 75, symbol: 'Re', name: '铼', en: 'Rhenium', category: 'transition_metal', period: 6, group: 7 }, { number: 76, symbol: 'Os', name: '锇', en: 'Osmium', category: 'transition_metal', period: 6, group: 8 },
    { number: 77, symbol: 'Ir', name: '铱', en: 'Iridium', category: 'transition_metal', period: 6, group: 9 }, { number: 78, symbol: 'Pt', name: '铂', en: 'Platinum', category: 'transition_metal', period: 6, group: 10 },
    { number: 79, symbol: 'Au', name: '金', en: 'Gold', category: 'transition_metal', period: 6, group: 11 }, { number: 80, symbol: 'Hg', name: '汞', en: 'Mercury', category: 'transition_metal', period: 6, group: 12 },
    { number: 81, symbol: 'Tl', name: '铊', en: 'Thallium', category: 'post_transition', period: 6, group: 13 }, { number: 82, symbol: 'Pb', name: '铅', en: 'Lead', category: 'post_transition', period: 6, group: 14 },
    { number: 83, symbol: 'Bi', name: '铋', en: 'Bismuth', category: 'post_transition', period: 6, group: 15 }, { number: 84, symbol: 'Po', name: '钋', en: 'Polonium', category: 'post_transition', period: 6, group: 16 },
    { number: 85, symbol: 'At', name: '砹', en: 'Astatine', category: 'halogen', period: 6, group: 17 }, { number: 86, symbol: 'Rn', name: '氡', en: 'Radon', category: 'noble_gas', period: 6, group: 18 },
    { number: 87, symbol: 'Fr', name: '钫', en: 'Francium', category: 'alkali', period: 7, group: 1 }, { number: 88, symbol: 'Ra', name: '镭', en: 'Radium', category: 'alkaline_earth', period: 7, group: 2 },
    { number: 89, symbol: 'Ac', name: '锕', en: 'Actinium', category: 'actinide', period: 7, group: 3 }, { number: 90, symbol: 'Th', name: 'Th', en: 'Thorium', category: 'actinide', period: 7, group: 3 },
    { number: 91, symbol: 'Pa', name: 'Pa', en: 'Protactinium', category: 'actinide', period: 7, group: 3 }, { number: 92, symbol: 'U', name: '铀', en: 'Uranium', category: 'actinide', period: 7, group: 3 },
    { number: 93, symbol: 'Np', name: 'Np', en: 'Neptunium', category: 'actinide', period: 7, group: 3 }, { number: 94, symbol: 'Pu', name: '钚', en: 'Plutonium', category: 'actinide', period: 7, group: 3 },
    { number: 95, symbol: 'Am', name: 'Am', en: 'Americium', category: 'actinide', period: 7, group: 3 }, { number: 96, symbol: 'Cm', name: 'Cm', en: 'Curium', category: 'actinide', period: 7, group: 3 },
    { number: 97, symbol: 'Bk', name: 'Bk', en: 'Berkelium', category: 'actinide', period: 7, group: 3 }, { number: 98, symbol: 'Cf', name: 'Cf', en: 'Californium', category: 'actinide', period: 7, group: 3 },
    { number: 99, symbol: 'Es', name: 'Es', en: 'Einsteinium', category: 'actinide', period: 7, group: 3 }, { number: 100, symbol: 'Fm', name: 'Fm', en: 'Fermium', category: 'actinide', period: 7, group: 3 },
    { number: 101, symbol: 'Md', name: 'Md', en: 'Mendelevium', category: 'actinide', period: 7, group: 3 }, { number: 102, symbol: 'No', name: 'No', en: 'Nobelium', category: 'actinide', period: 7, group: 3 },
    { number: 103, symbol: 'Lr', name: 'Lr', en: 'Lawrencium', category: 'actinide', period: 7, group: 3 }, { number: 104, symbol: 'Rf', name: 'Rf', en: 'Rutherfordium', category: 'transition_metal', period: 7, group: 4 },
    { number: 105, symbol: 'Db', name: 'Db', en: 'Dubnium', category: 'transition_metal', period: 7, group: 5 }, { number: 106, symbol: 'Sg', name: 'Sg', en: 'Seaborgium', category: 'transition_metal', period: 7, group: 6 },
    { number: 107, symbol: 'Bh', name: 'Bh', en: 'Bohrium', category: 'transition_metal', period: 7, group: 7 }, { number: 108, symbol: 'Hs', name: 'Hs', en: 'Hassium', category: 'transition_metal', period: 7, group: 8 },
    { number: 109, symbol: 'Mt', name: 'Mt', en: 'Meitnerium', category: 'transition_metal', period: 7, group: 9 }, { number: 110, symbol: 'Ds', name: 'Ds', en: 'Darmstadtium', category: 'transition_metal', period: 7, group: 10 },
    { number: 111, symbol: 'Rg', name: 'Rg', en: 'Roentgenium', category: 'transition_metal', period: 7, group: 11 }, { number: 112, symbol: 'Cn', name: 'Cn', en: 'Copernicium', category: 'transition_metal', period: 7, group: 12 },
    { number: 113, symbol: 'Nh', name: 'Nh', en: 'Nihonium', category: 'post_transition', period: 7, group: 13 }, { number: 114, symbol: 'Fl', name: 'Fl', en: 'Flerovium', category: 'post_transition', period: 7, group: 14 },
    { number: 115, symbol: 'Mc', name: 'Mc', en: 'Moscovium', category: 'post_transition', period: 7, group: 15 }, { number: 116, symbol: 'Lv', name: 'Lv', en: 'Livermorium', category: 'post_transition', period: 7, group: 16 },
    { number: 117, symbol: 'Ts', name: 'Ts', en: 'Tennessine', category: 'halogen', period: 7, group: 17 }, { number: 118, symbol: 'Og', name: 'Og', en: 'Oganesson', category: 'noble_gas', period: 7, group: 18 }
  ],

  // 常用保护基、超原子与 Markush 基团分类库
  COMMON_SUPERATOMS: {
    'Alkyl & Aryl Groups': [
      { symbol: 'Me', name: 'Methyl (Me)' }, { symbol: 'Et', name: 'Ethyl (Et)' },
      { symbol: 'nPr', name: 'n-Propyl (nPr)' }, { symbol: 'iPr', name: 'Isopropyl (iPr)' },
      { symbol: 'cPr', name: 'Cyclopropyl (cPr)' }, { symbol: 'nBu', name: 'n-Butyl (nBu)' },
      { symbol: 'iBu', name: 'Isobutyl (iBu)' }, { symbol: 'tBu', name: 'tert-Butyl (tBu)' },
      { symbol: 'cHex', name: 'Cyclohexyl (cHex)' }, { symbol: 'Ph', name: 'Phenyl (Ph)' },
      { symbol: 'Bn', name: 'Benzyl (Bn)' }, { symbol: 'Tol', name: 'Tolyl (Tol)' },
      { symbol: 'Mes', name: 'Mesityl (Mes)' }, { symbol: 'Naph', name: 'Naphthyl (Naph)' }
    ],
    'Protecting Groups': [
      { symbol: 'Boc', name: 'tert-Butoxycarbonyl (Boc)' }, { symbol: 'Fmoc', name: 'Fluorenylmethyloxycarbonyl (Fmoc)' },
      { symbol: 'Cbz', name: 'Carboxybenzyl (Cbz)' }, { symbol: 'Ac', name: 'Acetyl (Ac)' },
      { symbol: 'Bz', name: 'Benzoyl (Bz)' }, { symbol: 'Piv', name: 'Pivaloyl (Piv)' },
      { symbol: 'Ts', name: 'Tosyl (Ts)' }, { symbol: 'Ms', name: 'Mesyl (Ms)' },
      { symbol: 'Tf', name: 'Triflyl (Tf)' }, { symbol: 'TBDMS', name: 'tert-Butyldimethylsilyl (TBS)' },
      { symbol: 'TMS', name: 'Trimethylsilyl (TMS)' }, { symbol: 'TIPS', name: 'Triisopropylsilyl (TIPS)' },
      { symbol: 'THP', name: 'Tetrahydropyranyl (THP)' }, { symbol: 'Tr', name: 'Trityl (Tr)' },
      { symbol: 'PMB', name: 'p-Methoxybenzyl (PMB)' }
    ],
    'Functional Groups': [
      { symbol: 'OMe', name: 'Methoxy (OMe)' }, { symbol: 'OEt', name: 'Ethoxy (OEt)' },
      { symbol: 'OPh', name: 'Phenoxy (OPh)' }, { symbol: 'SMe', name: 'Methylthio (SMe)' },
      { symbol: 'NH2', name: 'Amino (NH2)' }, { symbol: 'NMe2', name: 'Dimethylamino (NMe2)' },
      { symbol: 'NO2', name: 'Nitro (NO2)' }, { symbol: 'SO2', name: 'Sulfonyl (SO2)' },
      { symbol: 'SO3H', name: 'Sulfonic acid (SO3H)' }, { symbol: 'COOH', name: 'Carboxyl (COOH)' },
      { symbol: 'COOMe', name: 'Methyl ester (COOMe)' }, { symbol: 'COOEt', name: 'Ethyl ester (COOEt)' },
      { symbol: 'CONH2', name: 'Carbamoyl (CONH2)' }, { symbol: 'CHO', name: 'Formyl (CHO)' },
      { symbol: 'CN', name: 'Cyano (CN)' }, { symbol: 'CF3', name: 'Trifluoromethyl (CF3)' },
      { symbol: 'OCF3', name: 'Trifluoromethoxy (OCF3)' }, { symbol: 'SF5', name: 'Pentafluorosulfanyl (SF5)' }
    ],
    'Markush & R-Groups': [
      { symbol: '*', name: 'Attachment Point (*)' }, { symbol: '_AP', name: 'Attachment Point (_AP)' },
      { symbol: 'R', name: 'Generic Substituent (R)' }, { symbol: 'R1', name: 'Substituent 1 (R1)' },
      { symbol: 'R2', name: 'Substituent 2 (R2)' }, { symbol: 'R3', name: 'Substituent 3 (R3)' },
      { symbol: 'R4', name: 'Substituent 4 (R4)' }, { symbol: 'R5', name: 'Substituent 5 (R5)' },
      { symbol: 'R6', name: 'Substituent 6 (R6)' }, { symbol: 'R7', name: 'Substituent 7 (R7)' },
      { symbol: 'R8', name: 'Substituent 8 (R8)' }, { symbol: 'X', name: 'Variable Heteroatom/Halogen (X)' },
      { symbol: 'Y', name: 'Variable Linker (Y)' }, { symbol: 'Z', name: 'Variable Heteroatom (Z)' },
      { symbol: 'Ar', name: 'Variable Aryl (Ar)' }, { symbol: 'Het', name: 'Variable Heteroaryl (Het)' },
      { symbol: 'Hal', name: 'Halogen (Hal)' }
    ]
  },

  ELEMENT_COLORS: {
    C: { light: '#1e293b', dark: '#94a3b8' },
    N: { light: '#2563eb', dark: '#3b82f6' },
    O: { light: '#2563eb', dark: '#3b82f6' },
    S: { light: '#2563eb', dark: '#3b82f6' },
    P: { light: '#2563eb', dark: '#3b82f6' },
    F: { light: '#2563eb', dark: '#3b82f6' },
    Cl: { light: '#2563eb', dark: '#3b82f6' },
    Br: { light: '#2563eb', dark: '#3b82f6' },
    I: { light: '#2563eb', dark: '#3b82f6' },
    H: { light: '#2563eb', dark: '#3b82f6' },
    B: { light: '#2563eb', dark: '#3b82f6' },
    Si: { light: '#2563eb', dark: '#3b82f6' },
    Na: { light: '#2563eb', dark: '#3b82f6' },
    K: { light: '#2563eb', dark: '#3b82f6' },
    Fe: { light: '#2563eb', dark: '#3b82f6' },
    Cu: { light: '#2563eb', dark: '#3b82f6' },
    Zn: { light: '#2563eb', dark: '#3b82f6' },
    Pd: { light: '#2563eb', dark: '#3b82f6' },
    Pt: { light: '#2563eb', dark: '#3b82f6' },
    '*': { light: '#7d5ba6', dark: '#a855f7' },
    _AP: { light: '#7d5ba6', dark: '#a855f7' },
    R: { light: '#7d5ba6', dark: '#a855f7' },
    R1: { light: '#7d5ba6', dark: '#a855f7' },
    R2: { light: '#7d5ba6', dark: '#a855f7' },
    R3: { light: '#7d5ba6', dark: '#a855f7' },
    X: { light: '#7d5ba6', dark: '#a855f7' }
  },

  BOND_NAMES: {
    1: 'Single (1)',
    2: 'Double (2)',
    3: 'Triple (3)',
    4: 'Aromatic (4)',
    5: 'Wedge (5)',
    6: 'Hash Wedge (6)',
    7: 'Coordinate/Wave'
  },

  BOND_TYPES: {
    1: { name: 'Single (1)', code: 'single', light: '#10b981', dark: '#34d399', width: 2.2 },
    2: { name: 'Double (2)', code: 'double', light: '#0284c7', dark: '#38bdf8', width: 2.2 },
    3: { name: 'Triple (3)', code: 'triple', light: '#ea580c', dark: '#fb923c', width: 2.0 },
    4: { name: 'Aromatic (4)', code: 'aromatic', light: '#7c3aed', dark: '#c084fc', width: 2.2 },
    5: { name: 'Wedge (5)', code: 'wedge', light: '#4f46e5', dark: '#818cf8', width: 2.5 },
    6: { name: 'Hash (6)', code: 'dash-wedge', light: '#e11d48', dark: '#fb7185', width: 2.5 }
  },

  STANDARD_ELEMENTS: new Set([
    'H', 'He', 'Li', 'Be', 'B', 'C', 'N', 'O', 'F', 'Ne', 'Na', 'Mg', 'Al', 'Si', 'P', 'S', 'Cl', 'Ar',
    'K', 'Ca', 'Sc', 'Ti', 'V', 'Cr', 'Mn', 'Fe', 'Co', 'Ni', 'Cu', 'Zn', 'Ga', 'Ge', 'As', 'Se', 'Br', 'Kr',
    'Rb', 'Sr', 'Y', 'Zr', 'Nb', 'Mo', 'Tc', 'Ru', 'Rh', 'Pd', 'Ag', 'Cd', 'In', 'Sn', 'Sb', 'Te', 'I', 'Xe',
    'Cs', 'Ba', 'La', 'Ce', 'Sm', 'Eu', 'Gd', 'Tb', 'Dy', 'Ho', 'Er', 'Tm', 'Yb', 'Lu',
    'Hf', 'Ta', 'W', 'Re', 'Os', 'Ir', 'Pt', 'Au', 'Hg', 'Tl', 'Pb', 'Bi', 'Po', 'At', 'Rn',
    'Fr', 'Ra', 'Ac', 'Th', 'Pa', 'U', 'Np', 'Pu'
  ]),

  FORCED_SUPERATOMS: new Set([
    'Ac', 'Ts', 'Ms', 'Tf', 'Ph', 'Bn', 'Bz', 'Tol', 'Mes', 'Naph', 'Boc', 'Fmoc', 'Cbz', 'Piv', 'TBDMS', 'TMS',
    'TIPS', 'THP', 'Tr', 'PMB', 'Me', 'Et', 'Pr', 'iPr', 'nPr', 'cPr', 'Bu', 'iBu', 'nBu', 'tBu', 'cHex',
    'OMe', 'OEt', 'OPh', 'SMe', 'NH2', 'NMe2', 'NO2', 'SO2', 'SO3H', 'COOH', 'CO2H', 'COOMe', 'COOEt', 'CONH2',
    'CHO', 'CN', 'CF3', 'OCF3', 'SF5', 'CH3', 'H3C', 'CH2', 'C2H5', 'CH2CH3', 'HO3S', 'SO2NH2', 'O2S', 'SOOO',
    'R', 'R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8', 'R9', 'R10', 'R11', 'R12',
    'W', 'X', 'Y', 'Z', 'Q', 'A', 'B', 'L', 'Ar', 'Het', 'Hal', '_AP', '*'
  ]),

  VALENCE_LIMITS: {
    C: 4, N: 3, O: 2, S: 2, P: 3, B: 3,
    Si: 4, Se: 2, Te: 2, F: 1, Cl: 1, Br: 1, I: 1, H: 1
  }
};

if (typeof window !== 'undefined') {
  window.ChemConstants = ChemConstants;
}
