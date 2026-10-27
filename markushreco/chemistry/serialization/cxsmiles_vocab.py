# -*- coding: utf-8 -*-
"""CXSMILES Tokenizer Vocabulary and Atomic Symbol Constants Module."""

import string
import numpy as np

ATOMIC_SYMBOLS = [
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne",
    "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar", "K", "Ca",
    "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn",
    "Ga", "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr",
    "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn",
    "Sb", "Te", "I", "Xe", "Cs", "Ba", "La", "Ce", "Pr", "Nd",
    "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb",
    "Lu", "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg",
    "Tl", "Pb", "Bi", "Po", "At", "Rn", "Fr", "Ra", "Ac", "Th",
    "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm",
    "Md", "No", "Lr", "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds",
    "Rg", "Cn", "Nh", "Fl", "Mc", "Lv", "Ts", "Og",
]

ATOMIC_SYMBOLS_EXCEPTIONS = ["B", "Rb", "Re"]


def build_default_cxsmiles_vocabulary():
    """Construct standard vocabulary dictionary for CXSMILES Tokenizer."""
    numbers_a = (
        [""]
        + [str(i) for i in list(range(0, 10))]
        + list(string.ascii_lowercase + string.ascii_uppercase)
    )
    numbers_b = (
        ["", "'"]
        + [str(i) for i in list(range(0, 10))]
        + list(string.ascii_lowercase + string.ascii_uppercase)
    )
    numbers_ab = [
        number_a + number_b for number_b in numbers_b for number_a in numbers_a
    ]
    numbers = ["", "'", "''"] + numbers_ab
    numbers = [
        n
        for n in numbers
        if (not (n in ATOMIC_SYMBOLS)) or (n in ATOMIC_SYMBOLS_EXCEPTIONS)
    ]

    vocab = {
        "rlabel": [
            "A", "B", "D", "E", "G", "J", "K", "L", "M", "Q", "T", "U", "V", "W", "X", "Y", "Z",
        ],
        "rlabel_number": [""]
        + [str(i) for i in list(range(0, 10))]
        + ["0" + str(i) for i in list(range(0, 10))],
        "rlabel_ring": [
            "A", "E", "G", "J", "K", "L", "M", "Q", "R", "T", "U", "V", "W", "X", "Y", "Z",
        ],
        "rlabel_ring_number": numbers,
        "smt": [c for c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"],
    }
    vocab["all_r_label"] = list(
        np.unique(vocab["rlabel"] + vocab["rlabel_ring"])
    )
    return vocab
