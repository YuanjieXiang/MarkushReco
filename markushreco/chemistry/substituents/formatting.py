import logging
import re
from .constant import ELEMENTS, PREFIXES, ABBRS, CONVERTIBLE_ELEMENTS, SUBSCRIPTS, SUPERSCRIPTS

log = logging.getLogger(__name__)
replacement_map = {**SUBSCRIPTS, **SUPERSCRIPTS}
trans_table = str.maketrans(replacement_map)

_RE_NAPHTHYL = re.compile(r'(\d+)-([A-Z][a-z]?)\s+naphthyl')
_RE_PUNCT_SPACE = re.compile(r'\s*([,\-\(\)=])\s*')
_RE_MULTI_SPACE = re.compile(r'\s+')
_RE_MULTI_HYPHEN = re.compile(r'-+')
_RE_MULT_PREFIX = re.compile(r'\b(di|tri|tetra)(?=[A-Z])', re.IGNORECASE)
_RE_ME_EXPAND = re.compile(r'Me(\d+)')


def convert_sup_sub_to_normal(text):
    return text.translate(trans_table)


def _preprocess(input_str):
    """Preprocess and normalize input R-group text, removing noise and standardizing characters.

    Args:
        input_str (str): Raw R-group text.

    Returns:
        str: Normalized R-group text.
    """
    input_str = convert_sup_sub_to_normal(input_str)

    # Replace full-width brackets with half-width standard equivalents
    input_str = (
        input_str.replace("（", "(")
        .replace("）", ")")
        .replace("∘", "O")
        # Stereochemical descriptors
        .replace("(rac)", "")
        .replace("(R)", "(r)")
        .replace("(S)", "(s)")
        # Geometric cis/trans descriptors
        .replace("(E)", "(e)")
        .replace("(Z)", "(z)")
        # Specific specialized formula patterns
        .replace("C6H5", "Ph")
        .replace("(Me)", "(CH3)")
        .replace("N3", "azido")
    )

    # Handle phenyl positional locants
    if 'C6H4' in input_str and input_str[0].isdigit():
        input_str = input_str.replace('C6H4', '')
        input_str = formula2iupac(input_str) + '-Ph'
    elif input_str.startswith('CH2Ph'):
        input_str = input_str.replace('CH2Ph', '')
        input_str = formula2iupac(input_str) + '-Bn'
    elif input_str.startswith("CH2-p-Ph"):
        input_str = input_str.replace('CH2-p-Ph', '')
        input_str = '4-' + formula2iupac(input_str) + '-Bn'

    # Normalize locant-halogen naphthyl patterns (e.g. 4-Br naphthyl -> 4-bromo-1-naphthyl)
    input_str = _RE_NAPHTHYL.sub(
        lambda m: f"{m.group(1)}-{CONVERTIBLE_ELEMENTS.get(m.group(2), m.group(2))}-1-naphthyl",
        input_str,
    )

    # Standardize whitespace: strip spaces around hyphens/brackets and compress multiple spaces
    input_str = _RE_PUNCT_SPACE.sub(r'\1', input_str)
    input_str = _RE_MULTI_SPACE.sub(' ', input_str).strip()

    input_str = _RE_MULTI_HYPHEN.sub('-', input_str)  # Merge consecutive hyphens
    input_str = _RE_MULT_PREFIX.sub(r'\1-', input_str)  # Standardize multiplier prefixes (e.g., di -> di-)
    input_str = _RE_ME_EXPAND.sub(r'(CH3)\1', input_str)  # Expand Me3 to (CH3)3
    return input_str


def formula2iupac(input_str):
    return input_str.replace('CH3', 'Me').replace('OH', 'hydroxy')


class ChemToken:
    def __init__(self, value, token_type, iupac_name=None, sub_tokens=None):
        self.value = value  # Literal string
        self.token_type = token_type  # "iupac", "abbr", "element", "formula_sign", "conj_sign", "prefix", "position", "combi", "other"
        self.iupac_name = iupac_name  # Converted IUPAC name for abbreviations
        self.sub_tokens = sub_tokens  # Tokens for nested parenthesized groups

    def __str__(self):
        sub_tokens_str = ", ".join(str(token) for token in self.sub_tokens) if self.sub_tokens is not None else '[]'
        return f"value: {self.value}, token_type: {self.token_type}, iupac_name: {self.iupac_name}, sub_tokens: [{sub_tokens_str}]"


def _tokenize(input_str: str):
    """Tokenize substituent group text using longest-prefix greedy DFS.
    Examples:
    OiPr -> [O, i, Pr], 
    (CH2)4-(p-F-Ph) -> [(CH2)4, -, (p-F-Ph)], Parenthesized parts are recursively tokenized

    Args:
        input_str (str): Preprocessed substituent text.

    Returns:
        tokens: List of parsed ChemToken instances.
        success: Whether tokenization succeeded.
    """
    tokens = []

    def dfs(cur_idx):
        if cur_idx >= len(input_str):
            return True
        # Left bracket, requires recursive tokenization
        if input_str[cur_idx] == '(' or input_str[cur_idx] == '[':
            right = _find_matching_parenthesis(input_str, cur_idx)
            if right == -1:
                return False
            # Single-character brackets are treated as stereochemical or locant prefix (e.g., (r), [b])
            if right - cur_idx == 2:
                end = right + 1
                tokens.append(ChemToken(input_str[cur_idx:end], 'prefix', input_str[cur_idx:end]))
                return dfs(end)

            # Otherwise process recursively
            sub_tokens, success = _tokenize(input_str[cur_idx + 1:right])
            if not success:
                return False
            # Account for trailing subscript multiplier digits after parentheses
            end = right + 1
            while end < len(input_str) and input_str[end].isdigit():
                end += 1
            tokens.append(ChemToken(input_str[cur_idx:end], 'combi', sub_tokens=sub_tokens))
            return dfs(end)
        # Capitalized token: IUPAC name, abbreviation, or chemical element
        elif input_str[cur_idx].isupper():
            end = cur_idx + 1
            while end < len(input_str) and input_str[end].islower():  # Allow trailing lowercase letters
                end += 1
            if 4 <= end - cur_idx:  # Potential capitalized IUPAC name
                # Handle leading oxygen (divalent, frequently at prefix; IUPAC names starting with O begin with Ox)
                # TODO: Identify further heteroatom prefix cases
                sub_str = input_str[cur_idx:end]
                if sub_str and sub_str[0] == 'O' and sub_str[1] != 'x':
                    end = cur_idx + 1
                else:
                    tokens.append(ChemToken(sub_str, "iupac"))
                    success = dfs(end)
                    if not success:
                        tokens.pop()
                    else:
                        return success
                    end = cur_idx + 3  # Maximum abbreviation length is 3
            for mid in range(end, cur_idx, -1):
                sub_str = input_str[cur_idx:mid]
                if sub_str in ABBRS:  # Matched known chemical abbreviation
                    tokens.append(ChemToken(sub_str, "abbr", ABBRS[sub_str]))
                    success = dfs(mid)
                    if not success:
                        tokens.pop()
                    else:
                        return success
                # Match chemical elements
                if len(sub_str) <= 2:
                    # Elements convertible to IUPAC, allowed at end or without trailing digits
                    if (mid == len(input_str) or not input_str[mid].isdigit()) and sub_str in CONVERTIBLE_ELEMENTS:
                        tokens.append(ChemToken(sub_str, "element", CONVERTIBLE_ELEMENTS[sub_str]))
                        success = dfs(mid)
                        if not success:
                            tokens.pop()
                        else:
                            return success
                    if sub_str in ELEMENTS:
                        # General elements, append trailing subscript digits
                        while mid < len(input_str) and input_str[mid].isdigit():
                            mid += 1
                        tokens.append(ChemToken(input_str[cur_idx:mid], "element"))
                        success = dfs(mid)
                        if not success:
                            tokens.pop()
                        else:
                            return success
        # Lowercase token: locant abbreviation, isotope prefix, or IUPAC fragment
        elif input_str[cur_idx].islower():
            end = cur_idx + 1
            while end < len(input_str) and input_str[end].islower():  # Match trailing lowercase letters
                end += 1
            if end - cur_idx == 1 and input_str[cur_idx:end] in PREFIXES:  # Identified locant or isotopic prefix
                prefix = PREFIXES[input_str[cur_idx:end]]  # Append trailing hyphen connector
                if end < len(input_str) and input_str[end] == '-':
                    end += 1
                tokens.append(ChemToken(input_str[cur_idx:end], 'prefix', prefix))
                return dfs(end)
            else:  # IUPAC name fragment
                tokens.append(ChemToken(input_str[cur_idx:end], 'iupac'))
                return dfs(end)
        # Numeric prefix: locant position or indicated hydrogen (e.g. 1H, 2H)
        elif input_str[cur_idx].isdigit():
            end = cur_idx + 1
            while end < len(input_str) and (input_str[end].isdigit() or input_str[end] == ',' or input_str[end] == 'H'):
                end += 1
            sub_str = input_str[cur_idx:end]
            token_type = 'iupac' if sub_str.endswith("H") else 'position'
            tokens.append(ChemToken(sub_str, token_type))
            return dfs(end)
        # Formula-specific bond or formal charge symbols
        elif input_str[cur_idx] in ('=', '+'):
            tokens.append(ChemToken(input_str[cur_idx:cur_idx + 1], 'formula_sign'))
            return dfs(cur_idx + 1)
        # General hyphen or connectivity delimiter
        elif input_str[cur_idx] == '-':
            tokens.append(ChemToken(input_str[cur_idx:cur_idx + 1], 'conj_sign'))
            return dfs(cur_idx + 1)
        # Comma or semicolon delimiters
        elif input_str[cur_idx] in (',', ';'):
            tokens.append(ChemToken(input_str[cur_idx:cur_idx + 1], 'sep'))
            return dfs(cur_idx + 1)
        # Whitespace, skip
        elif input_str[cur_idx] == ' ':
            return dfs(cur_idx + 1)
        # Other characters (e.g. quotes), ignored
        elif input_str[cur_idx] in ("'", '"'):  # Known OCR noise characters
            return False
        else:
            tokens.append(ChemToken(input_str[cur_idx:cur_idx + 1], 'other'))
            return dfs(cur_idx + 1)

        return False

    success = dfs(0)
    return tokens, success


def _find_matching_parenthesis(context, start):
    """
    Find matching closing bracket position for an opening bracket.
    
    Args:
        s (str): Input string.
        start (int): Starting index of opening bracket.
        
    Returns:
        int: Index of matching closing bracket, or -1 if unmatched.
    """
    stack = []
    brackets = {')': '(', ']': '['}  # Bracket pairs
    if context[start] not in brackets.values():
        return -1  # Ensure starting character is an opening bracket
    stack.append((context[start], start))
    for i in range(start + 1, len(context)):
        char = context[i]
        if char in brackets.values():  # Opening bracket
            stack.append((char, i))
        elif char in brackets:  # Closing bracket
            if stack and stack[-1][0] == brackets[char]:  # Check bracket match
                stack.pop()
                if not stack:  # Stack empty -> matched outer bracket
                    return i
            else:
                return -1  # Mismatched bracket
    return -1  # Unmatched bracket


class ChemGroup:
    def __init__(self, value, group_type, tokens):
        self.group_type = group_type  # "iupac", "formula"
        self.value = value  # Concrete string ready for SMILES conversion
        self.tokens = tokens  # Original tokens for inspection and debugging

    def __str__(self):
        tokens_str = ", ".join(str(token) for token in self.tokens)
        return f"group_type: {self.group_type}, value: {self.value}, tokens: {tokens_str}"


def _get_token_state(token):
    if token.token_type in ('iupac', 'abbr', 'position', 'prefix') or (token.token_type == 'element' and token.iupac_name is not None):
        return 'iupac'
    elif (token.token_type == 'element' and token.iupac_name is None) or token.token_type == 'formula_sign':
        return 'formula'
    else:
        return 'middle'


def _combine(tokens):
    """Greedily assemble tokens into minimal contiguous group chunks.

    Args:
        tokens (list[ChemToken]): Array of ChemToken objects, optionally nested.
    """

    def _submit():
        nonlocal assemble, now_state
        if not assemble:
            log.debug(f"empty assemble!")
            return False
        value = ""
        # Assemble into condensed formula, direct concatenation
        if now_state == "formula":
            group_type = "formula"
            for token in assemble:
                # If starting with (CH3), locate first token after brackets as backbone
                if value.startswith('(CH3)'):
                    value = token.value + value
                else:
                    value += token.value
        # Assemble IUPAC name; note O and S convert to suffixes (-oxy or -thio)
        else:
            group_type = "iupac"
            suffix = None  # Suffix for -oxy or -thio
            accept_suffix = False  # Whether suffix insertion is allowed
            for token in assemble:
                # Heteroatom suffix encountered
                if token.value == 'O' or token.value == 'S':
                    if accept_suffix:
                        value += token.iupac_name
                    elif not suffix:
                        suffix = token.iupac_name
                    else:
                        log.error(f"Continuous Suffix: {str(assemble)}")
                        return False
                # Standard IUPAC name fragment
                elif token.token_type == 'iupac':
                    value += token.value
                    accept_suffix = True
                # Prefix segment; cannot be followed immediately by suffix
                elif token.token_type == 'prefix':
                    value += token.iupac_name
                # Abbreviation or convertible element
                elif token.iupac_name is not None:
                    if accept_suffix:
                        value += '-'  # Prepend hyphen to intermediate/trailing abbreviations
                    value += token.iupac_name
                    accept_suffix = True
                # Other tokens: filtered out by default
                elif token.token_type == 'other':
                    log.debug(f'Other sign {token.value} has been filtered')
                    continue
                # Locant position or connector
                else:
                    if suffix is not None and token.token_type == 'conj_sign':  # Skip hyphen when awaiting suffix (e.g., O-alkyl)
                        continue
                    value += token.value
                    accept_suffix = False

                if accept_suffix and suffix is not None:
                    value += suffix
                    suffix = None
                    accept_suffix = False
            if suffix:
                log.error(f"Superfluous Suffix: {str(assemble)}")
                return False

        # Commit current group
        combined_groups.append(ChemGroup(value, group_type, assemble))
        # Reset accumulator and state
        now_state = 'middle'
        assemble = []
        return True

    combined_groups = []
    now_state = 'middle'
    assemble = []
    for token in tokens:
        token: ChemToken
        # Comma/semicolon delimiter: commit current group and reset
        if token.token_type == 'sep':
            if assemble:
                if not _submit():
                    return []
            now_state = 'middle'
        # Composite type: nested parenthesized substructure, dispatch across cases
        elif token.token_type == 'combi':
            sub_combined_groups = _combine(token.sub_tokens)
            # Substructure yields multiple groups (composite fragment)
            if len(sub_combined_groups) > 1:
                if not _submit():
                    return []
                # Append resolved substructure groups
                log.info(f"Combined group: {token.value}")
                combined_groups.append(sub_combined_groups)
            # Single-group substructure: handle as IUPAC or condensed formula
            elif len(sub_combined_groups) == 1:
                single_group = sub_combined_groups[0]
                single_group: ChemGroup
                # Incompatible with prior accumulator: commit existing group first
                if now_state != 'middle' and now_state != single_group.group_type:
                    if not _submit():
                        return []

                # Condensed formula uses raw string (retaining trailing multipliers)
                if single_group.group_type == 'formula':
                    assemble.append(ChemToken(token.value, 'element'))
                    now_state = 'formula'
                # IUPAC uses parsed text wrapped in parentheses
                else:
                    assemble.append(ChemToken(f'({single_group.value})', 'iupac'))
                    now_state = 'iupac'
            else:
                log.error(f'Failed to process the substructure: {token.sub_tokens}')
                return []
        # General case (condensed formula or IUPAC name)
        else:
            new_state = _get_token_state(token)
            if now_state != 'middle' and new_state != 'middle' and now_state != new_state:
                if not _submit():
                    return []
            if now_state != new_state and new_state != 'middle':
                now_state = new_state
            assemble.append(token)
    _submit()
    return combined_groups


def format(raw_group_text):
    """Convert raw substituent text into a list of parsed group fragments for SMILES resolution.

    Args:
        raw_group_text (str): Raw substituent string.

    Returns:
        list: List of parsed group representations.
    """
    standard_group_text = _preprocess(raw_group_text)  # Preprocessing and text normalization
    tokens, success = _tokenize(standard_group_text)  # Tokenize normalized string
    if not success:
        log.debug(f"Unable to format {raw_group_text}")
        for token in tokens:
            log.debug(token)
        return None

    combined_groups = _combine(tokens)  # Greedily combine tokens into minimal group chunks
    return combined_groups
