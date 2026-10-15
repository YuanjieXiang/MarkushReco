import re
from typing import List

from markushreco.core.constants import (
    SUBSCRIPTS,
    SUPERSCRIPTS,
    ELEMENT_SYMBOLS as ELEMENTS,
    CSV_ABBREVIATIONS_MAP,
    get_element_valences,
)

RGROUP_SYMBOLS = [
    'R', 'R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7', 'R8', 'R9', 'R10', 'R11', 'R12',
    'Ra', 'Rb', 'Rc', 'Rd', 'X', 'Y', 'Z', 'Q', 'A', 'E', 'Ar'
]

PREFIXES = {
    'o': 'ortho-', 'm': 'meta-', 'p': 'para-',
    'i': 'iso-', 's': 'sec-', 't': 'tert-', 'n': '', 'c': 'cyclo-',
}

# Base valence order for DFS chain resolution
VALENCES = {
    "H": [1], "Li": [1], "Be": [2], "B": [3], "C": [4], "N": [3, 5], "O": [2], "F": [1],
    "Na": [1], "Mg": [2], "Al": [3], "Si": [4], "P": [5, 3], "S": [6, 2, 4], "Cl": [1], "K": [1], "Ca": [2],
    "Br": [1], "I": [1]
}
for _sym in ELEMENTS:
    if _sym not in VALENCES:
        VALENCES[_sym] = get_element_valences(_sym)


class Substitution:
    """Lightweight container for chemical shorthand abbreviations."""
    __slots__ = ("abbrvs", "smarts", "smiles", "probability")

    def __init__(self, abbrvs, smarts: str = "", smiles: str = "", probability: float = 1.0):
        self.abbrvs = abbrvs if isinstance(abbrvs, list) else [abbrvs]
        self.smarts = smarts
        self.smiles = smiles
        self.probability = probability


# Supplemental abbreviations to ensure complete coverage for formula matching
_SUPPLEMENTAL_ABBRS = {
    'Cbm': '[C](=O)N',
    'Py': '[c]1ncccc1',
    'Suc': '[C](=O)CCC(=O)O',
    'TBZ': '[C](=S)c1ccccc1',
    'NCF3': '[NH]C(F)(F)F',
}

# Unified abbreviation dictionary powered by data/abbreviations.csv (2800+ entries)
ABBREVIATIONS = {
    abbr: Substitution([abbr], smiles=smi.lstrip('*'))
    for abbr, smi in {**CSV_ABBREVIATIONS_MAP, **_SUPPLEMENTAL_ABBRS}.items()
}

_sorted_abbr_keys = sorted(ABBREVIATIONS.keys(), key=len, reverse=True)
FORMULA_REGEX = re.compile('(' + '|'.join(map(re.escape, _sorted_abbr_keys)) + '|R[0-9]*|[A-Z][a-z]+|[A-Z]|[0-9]+|\(|\))')

# TODO: 原子序，用于处理位置信息

ABBRS = {
    'Me': 'methyl',
    'Et': 'ethyl',
    'Pr': 'propyl',
    'Cy': 'cyclohexyl',
    'Bu': 'butyl',
    'Hex': 'hexyl',
    'Ph': 'phenyl',
    'Bn': 'benzyl',
    'Fo': 'formyl',
    'Ac': 'acetyl',
    'Bz': 'benzoyl',
    'Cbz': 'benzyloxycarbonyl',
    'Boc': 'tert-butoxycarbonyl',
    'Ms': 'mesyl',
    'Py': 'pyridyl',
    'Tos': 'tosyl',
    'THP': 'tetrahydropyranyl',
}

CONVERTIBLE_ELEMENTS = {
    'H': 'hydro',
    'F': 'fluoro',
    'Cl': 'chloro',
    'Br': 'bromo',
    'I': 'iodo',
    'O': '-oxy',
    'S': '-thio',
    'P': 'phosphino',
    'Si': 'silyl',
}

MULTIPLIERS = {
    'di': 2,
    'tri': 3,
    'tetra': 4,
    'penta': 5,
    'hexa': 6,
}

FORMULA_ISOMERS = {
    'COO': [
        {
            'name': 'ester/carboxylate',
            'smiles': '*C(=O)O*',
            'valence': 2,
            'rad_smiles': '[C](=O)[O]',
            'description': 'ester or carboxylate linker (-C(=O)O-)',
        },
        {
            'name': 'peroxide ether',
            'smiles': '*C(*)(*)OO*',
            'valence': 4,
            'rad_smiles': '[C]O[O]',
            'description': 'peroxide ether linker (-C-O-O-)',
        },
    ],
    'O2C': [
        {
            'name': 'ester/carboxylate',
            'smiles': '*OC(=O)*',
            'valence': 2,
            'rad_smiles': '[O]C(=O)',
            'description': 'ester or carboxylate linker (-O-C(=O)-)',
        },
        {
            'name': 'peroxide ether',
            'smiles': '*OOC(*)(*)*',
            'valence': 4,
            'rad_smiles': '[O]O[C]',
            'description': 'peroxide ether linker (-O-O-C-)',
        },
    ],
    'CS2': [
        {
            'name': 'dithiocarboxylate',
            'smiles': '*C(=S)S*',
            'valence': 2,
            'rad_smiles': '[C](=S)[S]',
            'description': 'dithiocarboxylate linker (-C(=S)S-)',
        },
        {
            'name': 'dithioether',
            'smiles': '*C(*)(*)SS*',
            'valence': 4,
            'rad_smiles': '[C]S[S]',
            'description': 'dithioether linker (-C-S-S-)',
        },
    ],
    'S2C': [
        {
            'name': 'dithiocarboxylate',
            'smiles': '*SC(=S)*',
            'valence': 2,
            'rad_smiles': '[S]C(=S)',
            'description': 'dithiocarboxylate linker (-S-C(=S)-)',
        },
        {
            'name': 'dithioether',
            'smiles': '*SSC(*)(*)*',
            'valence': 4,
            'rad_smiles': '[S]S[C]',
            'description': 'dithioether linker (-S-S-C-)',
        },
    ],
    'SO2': [
        {
            'name': 'sulfone',
            'smiles': '*S(=O)(=O)*',
            'valence': 2,
            'rad_smiles': '[S](=O)(=O)',
            'description': 'sulfone linker (-S(=O)2-)',
        },
        {
            'name': 'sulfite ester',
            'smiles': '*OS(=O)O*',
            'valence': 2,
            'rad_smiles': '[O]S(=O)[O]',
            'description': 'sulfite ester linker (-O-S(=O)-O-)',
        },
    ],
    'O2S': [
        {
            'name': 'sulfone',
            'smiles': '*S(=O)(=O)*',
            'valence': 2,
            'rad_smiles': '[S](=O)(=O)',
            'description': 'sulfone linker (-S(=O)2-)',
        },
        {
            'name': 'sulfite ester',
            'smiles': '*OS(=O)O*',
            'valence': 2,
            'rad_smiles': '[O]S(=O)[O]',
            'description': 'sulfite ester linker (-O-S(=O)-O-)',
        },
    ],
    'COS': [
        {
            'name': 'thiocarboxylate',
            'smiles': '*C(=O)S*',
            'valence': 2,
            'rad_smiles': '[C](=O)[S]',
            'description': 'thiocarboxylate linker (-C(=O)S-)',
        },
        {
            'name': 'thionocarboxylate',
            'smiles': '*C(=S)O*',
            'valence': 2,
            'rad_smiles': '[C](=S)[O]',
            'description': 'thionocarboxylate linker (-C(=S)O-)',
        },
    ],
    'CONH': [
        {
            'name': 'amide',
            'smiles': '*C(=O)N*',
            'valence': 2,
            'rad_smiles': '[C](=O)[NH]',
            'description': 'amide linker (-C(=O)NH-)',
        },
    ],
}
