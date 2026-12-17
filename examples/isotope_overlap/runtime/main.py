"""Nominal m/z interference screening. References and limitations in README.md."""
import json
import re
import sys


# Mass numbers with terrestrial composition reported by CIAAW (2024).
# These are membership sets, not abundances or isotope-ratio coefficients.
ISOTOPES = {
    "H": [1, 2], "He": [3, 4], "Li": [6, 7], "Be": [9], "B": [10, 11], "C": [12, 13],
    "N": [14, 15], "O": [16, 17, 18], "F": [19], "Ne": [20, 21, 22], "Na": [23],
    "Mg": [24, 25, 26], "Al": [27], "Si": [28, 29, 30], "P": [31], "S": [32, 33, 34, 36],
    "Cl": [35, 37], "Ar": [36, 38, 40], "K": [39, 40, 41], "Ca": [40, 42, 43, 44, 46, 48],
    "Sc": [45], "Ti": [46, 47, 48, 49, 50], "V": [50, 51], "Cr": [50, 52, 53, 54], "Mn": [55],
    "Fe": [54, 56, 57, 58], "Co": [59], "Ni": [58, 60, 61, 62, 64], "Cu": [63, 65],
    "Zn": [64, 66, 67, 68, 70], "Ga": [69, 71], "Ge": [70, 72, 73, 74, 76], "As": [75],
    "Se": [74, 76, 77, 78, 80, 82], "Br": [79, 81], "Kr": [78, 80, 82, 83, 84, 86],
    "Rb": [85, 87], "Sr": [84, 86, 87, 88], "Y": [89], "Zr": [90, 91, 92, 94, 96], "Nb": [93],
    "Mo": [92, 94, 95, 96, 97, 98, 100], "Ru": [96, 98, 99, 100, 101, 102, 104], "Rh": [103],
    "Pd": [102, 104, 105, 106, 108, 110], "Ag": [107, 109],
    "Cd": [106, 108, 110, 111, 112, 113, 114, 116], "In": [113, 115],
    "Sn": [112, 114, 115, 116, 117, 118, 119, 120, 122, 124], "Sb": [121, 123],
    "Te": [120, 122, 123, 124, 125, 126, 128, 130], "I": [127],
    "Xe": [124, 126, 128, 129, 130, 131, 132, 134, 136], "Cs": [133],
    "Ba": [130, 132, 134, 135, 136, 137, 138], "La": [138, 139], "Ce": [136, 138, 140, 142],
    "Pr": [141], "Nd": [142, 143, 144, 145, 146, 148, 150],
    "Sm": [144, 147, 148, 149, 150, 152, 154], "Eu": [151, 153],
    "Gd": [152, 154, 155, 156, 157, 158, 160], "Tb": [159],
    "Dy": [156, 158, 160, 161, 162, 163, 164], "Ho": [165],
    "Er": [162, 164, 166, 167, 168, 170], "Tm": [169],
    "Yb": [168, 170, 171, 172, 173, 174, 176], "Lu": [175, 176],
    "Hf": [174, 176, 177, 178, 179, 180], "Ta": [180, 181], "W": [180, 182, 183, 184, 186],
    "Re": [185, 187], "Os": [184, 186, 187, 188, 189, 190, 192], "Ir": [191, 193],
    "Pt": [190, 192, 194, 195, 196, 198], "Au": [197],
    "Hg": [196, 198, 199, 200, 201, 202, 204], "Tl": [203, 205], "Pb": [204, 206, 207, 208],
    "Bi": [209], "Th": [230, 232], "Pa": [231], "U": [234, 235, 238],
}

# Selected reported ions only. Each repeated atom is written out. Never combine
# arbitrary measured peaks. The nominal mass is derived from each fixed formula.
IONS = {
    "polyatomic": """
        12C12C 12C14N 13C14N 14N14N 12C16O 14N15N 14N14N1H 13C16O
        14N16O1H 16O16O 16O16O1H 16O17O 16O18O 12C16O16O
        12C16O16O1H 28Si16O1H 14N16O16O 30Si16O1H 12C35Cl 36Ar12C
        32S16O1H 35Cl14N 36Ar14N 34S16O1H 37Cl14N 40Ar12C 35Cl16O1H
        38Ar14N 40Ar13C 40Ar14N 37Cl16O1H 40Ar14N1H 23Na32S 40Ar15N
        40Ar16O1H 40Ca16O1H 23Na35Cl 42Ca16O1H 24Mg35Cl 36Ar23Na
        23Na37Cl 43Ca16O1H 44Ca16O1H 40Ar23Na 31P16O16O 32S16O16O
        32S32S 40Ar25Mg 32S33S 40Ar26Mg 34S16O16O 32S34S 35Cl16O16O
        40Ar14N14N 36Ar32S 35Cl16O18O 36Ar33S 35Cl35Cl 36Ar35Cl 40Ar31P
        36Ar36Ar 40Ar16O16O 40Ar34S 36Ar38Ar 37Cl37Cl
        40Ar35Cl 38Ar37Cl 36Ar38Ar1H 40Ar36Ar 38Ar38Ar 40Ar37Cl 40Ar36Ar1H
        40Ar38Ar 38Ar40Ca 40Ar39K 40Ar40Ar 40Ar40Ar1H 12C35Cl35Cl
        40Ar46Ti 40Ar48Ti 40Ar48Ca 40Ar49Ti 40Ar50Ti 40Ar50Cr 40Ar51V
        40Ar53Cr 40Ar55Mn 40Ar59Co 40Ar61Ni 40Ar63Cu 86Sr16O1H 40Ar65Cu
        88Sr16O1H 90Zr16O1H 40Ar68Zn 92Zr16O1H 94Zr16O1H 98Mo16O1H
        40Ar85Rb 136Ba16O1H 186W16O1H
    """,
    "oxide": """
        14N16O 15N16O 27Al16O 28Si16O 29Si16O 31P16O 32S16O 33S16O
        34S16O 35Cl16O 36Ar16O 37Cl16O 38Ar16O 39K16O 40Ar16O 40Ca16O
        40Ar17O 40Ar18O 42Ca16O 43Ca16O 44Ca16O 45Sc16O 46Ti16O
        47Ti16O 48Ti16O 49Ti16O 50Ti16O 55Mn16O 56Fe16O 59Co16O
        79Br16O 81Br16O 83Kr16O 84Sr16O 85Rb16O 86Sr16O 87Sr16O
        89Y16O 90Zr16O 91Zr16O 92Zr16O 92Mo16O 95Mo16O 96Ru16O
        98Mo16O 98Ru16O 99Ru16O 100Ru16O 101Ru16O 102Ru16O 102Pd16O
        103Rh16O 104Ru16O 104Pd16O 105Pd16O 106Pd16O 108Pd16O 109Ag16O
        110Pd16O 135Ba16O 137Ba16O 139La16O 141Pr16O 143Nd16O 147Sm16O
        149Sm16O 150Sm16O 151Eu16O 153Eu16O 156Gd16O 157Gd16O 159Tb16O
        161Dy16O 165Ho16O 166Er16O 169Tm16O 173Yb16O 175Lu16O 177Hf16O
        179Hf16O 181Ta16O 187Re16O 189Os16O 190Pt16O 191Ir16O 192Pt16O
        193Ir16O
    """,
    "hydride": """
        32S1H 34S1H 36Ar1H 38Ar1H 40Ar1H 85Rb1H 88Sr1H 89Y1H 94Zr1H
        98Mo1H 98Ru1H 100Mo1H 100Ru1H 107Ag1H 138Ba1H
    """,
    "double": """
        90Zr 136Ba 142Ce 142Nd 150Nd 150Sm 156Gd 156Dy 160Gd
        170Er 170Yb 172Yb 178Hf 180Hf 182W 186W
    """,
}

# Candidate tracer ions, in preference order. A monitored precursor does not
# measure the molecular or doubly charged interference itself.
TRACERS = """
    C13 C12 Na23 Mg24 Mg25 Al27 Si29 Si30 Si28 P31 S34 S33 S32 Cl37 Cl35 K39 K41
    Ca44 Ca43 Ca42 Ti49 Ti47 Ti48 V51 Cr52 Cr53 Sc45 Mn55 Fe57 Fe56 Co59 Ni60 Ni62
    Cu63 Cu65 Zn66 Zn68 Ga71 Ga69 Ge72 Ge73 Se82 Se77 Br79 Br81 Kr83 Rb85 Sr88 Sr86
    Y89 Zr90 Zr91 Mo95 Mo97 Ru101 Ru99 Rh103 Pd105 Ag107 Ag109 Cd111 Cd114 In115
    Sn118 Sn120 Sb121 Sb123 Te125 Xe129 Xe131 Ba137 Ba135 La139 Ce140 Pr141 Nd146
    Nd145 Sm147 Sm149 Eu153 Eu151 Gd157 Gd155 Tb159 Dy163 Dy161 Ho165 Er167 Er166
    Tm169 Yb172 Yb173 Lu175 Hf178 Hf177 Ta181 W182 W183 Re185 Os189 Os188 Ir193
    Ir191 Pt195 Pt194 Au197 Hg202 Hg200 Tl205 Tl203 Pb208 Pb206 Bi209
""".split()


def index_ions():
    index = {}
    for kind, formulas in IONS.items():
        for formula in formulas.split():
            atoms = re.findall(r"([0-9]+)([A-Z][a-z]?)", formula)
            charge = 2 if kind == "double" else 1
            mass, remainder = divmod(sum(int(n) for n, _ in atoms), charge)
            if remainder or "".join(n + el for n, el in atoms) != formula:
                raise ValueError("Invalid reference ion")
            precursor = next((el for _, el in atoms if el not in {"Ar", "O", "N", "H"}), None)
            index.setdefault(mass, []).append((kind, formula + "+" * charge, precursor))
    return index


BY_MASS = index_ions()
MASS = {el + str(n): n for el, numbers in ISOTOPES.items() for n in numbers}
MONITORS = {}
for key in TRACERS:
    MONITORS.setdefault(key.rstrip("0123456789"), []).append(key)


def calculate(data, parameters):
    channels = data["channels"]
    available = set(channels)
    findings = []
    for channel in channels:
        mass = MASS.get(channel)
        if mass is None:
            continue
        candidates = [("isobar", f"{mass}{el}+", el) for el, numbers in ISOTOPES.items()
                      if mass in numbers and channel != el + str(mass)]
        candidates.extend(BY_MASS.get(mass, ()))
        for kind, species, precursor in candidates:
            # Never recommend a monitor at the very same nominal m/z.
            choices = [c for c in MONITORS.get(precursor, ()) if MASS[c] != mass]
            monitor = next((c for c in choices if c in available), choices[0] if choices else None)
            findings.append(dict(channel=channel, species=species, kind=kind, monitor=monitor))
    if len(findings) > 4096:
        raise ValueError("Too many findings")
    return findings


if __name__ == "__main__":
    req = json.loads(sys.stdin.buffer.read())
    if req["format"] != "ablate.analysis/1" or req["method"] != "overlap":
        raise ValueError("Wrong method")
    data = req["input"]
    result = calculate(data, req["parameters"])
    notes = ["Nominal m/z only. No intensities used or corrected. The list is not exhaustive."]
    missing = [c for c in data["channels"] if c not in MASS]
    if missing:
        notes.append(f"Skipped {len(missing)} channels without a listed isotope: " +
                     ", ".join(missing[:12]) + ("..." if len(missing) > 12 else ""))
    reply = dict(status="ok", result=result, algorithm_version="1.0.0", diagnostics=notes)
    sys.stdout.buffer.write(json.dumps(reply, allow_nan=False).encode("utf-8"))
