import argparse
import json
import logging
from collections import defaultdict
from pathlib import Path
from typing import Any

import bidsschematools.schema as bst_schema

logging.getLogger("bidsschematools").setLevel(logging.WARNING)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

VOCAB_METADATA = {
    "namespace_prefix": "nidm",
    "namespace_url": "http://purl.org/nidash/nidm#",
    "vocabulary_name": "Neurobagel vocabulary of imaging modality terms",
    "version": "1.0.0",
}

LEGACY_NIDM_TERMS = {
    "T1w": {
        "name": "T1-weighted image",
        "id": "T1Weighted",
    },
    "T2w": {
        "name": "T2-weighted image",
        "id": "T2Weighted",
    },
    "dwi": {
        "name": "Diffusion-weighted image",
        "id": "DiffusionWeighted",
    },
    "bold": {
        "name": "Blood-Oxygen-Level Dependent image",
        "id": "FlowWeighted",
    },
    "asl": {
        "name": "Arterial Spin Labeling",
        "id": "ArterialSpinLabeling",
    },
    "eeg": {
        "name": "Electroencephalography",
        "id": "Electroencephalography",
    },
    "meg": {
        "name": "Magnetoencephalography",
        "id": "Magnetoencephalography",
    },
    "pet": {
        "name": "Positron Emission Tomography",
        "id": "PositronEmissionTomography",
    },
}

# For reference
# INCLUDE_DATATYPES = [
#     "anat", "dwi", "eeg", "emg", "fmap", "func",
#     "ieeg", "meg", "micr", "mrs", "nirs", "perf", "pet",
# ]
EXCLUDE_DATATYPES = [
    "beh",
    "channels",
    "events",
    "motion",
    "photo",
    "task",
]
DEPRECATION_DESCRIPTORS = ["deprecated", "replaced", "**change:**"]

# Deprecated BIDS suffixes retained because they remain in active use
# (including bids-examples) and have unambiguous labels.
INCLUDE_DEPRECATED_SUFFIXES = {"FLASH"}

# Primary datatype assignments for imaging suffixes that appear in multiple
# BIDS raw datatypes (the Neurobagel vocab schema expects a single data_type).
MULTI_DATATYPE_PRIMARY_MAP = {
    "m0scan": "perf",
    "S0map": "dwi",
    "sbref": "func",
}

# Disambiguate BIDS suffixes that share identical display names in the schema.
LABEL_OVERRIDES = {
    "magnitude1": "Magnitude (first echo)",
    "magnitude2": "Magnitude (second echo)",
    "phase1": "Phase (first echo)",
    "phase2": "Phase (second echo)",
}


def get_suffix_lookup(schema: Any) -> dict[str, dict[str, Any]]:
    """
    Build a mapping from BIDS suffix string (`value`) to its schema object dict.

    Using `value` rather than the schema object key handles suffixes whose key
    differs from their filename suffix (for example, `TwoPE` -> `2PE`).
    """
    return {
        suffix_obj["value"]: suffix_obj.to_dict()
        for suffix_obj in schema.objects.suffixes.values()
    }


def create_vocab_term_for_suffix(
    suffix: str,
    datatype: str,
    suffix_by_value: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Create a Neurobagel vocabulary entry for a given BIDS suffix."""
    bids_suffix_info = suffix_by_value[suffix]

    # If suffix is in legacy NIDM terms, use the legacy label and id for now
    if suffix in LEGACY_NIDM_TERMS:
        legacy_term = LEGACY_NIDM_TERMS[suffix]
        term_id = legacy_term["id"]
        term_name = legacy_term["name"]
    else:
        term_id = suffix
        term_name = LABEL_OVERRIDES.get(
            suffix, bids_suffix_info["display_name"]
        )

    return {
        "id": term_id,
        "name": term_name,
        # TODO: Once https://github.com/neurobagel/planning/issues/329 is addressed,
        # can consider removing 'abbreviation' since it will be the same as the 'id'
        "abbreviation": suffix,
        "description": bids_suffix_info["description"].rstrip("\n"),
        # Some suffixes are associated with multiple datatypes (e.g., "sbref");
        # we resolve or filter these and unpack the list to a string later
        "data_type": [datatype],
    }


def get_terms_with_duplicate_labels(
    terms: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    terms_by_label = defaultdict(list)

    for term in terms:
        key = term["name"].casefold()
        terms_by_label[key].append(term)

    return {
        label: matched_terms
        for label, matched_terms in terms_by_label.items()
        if len(matched_terms) > 1
    }


def build_imaging_vocab_terms(schema: Any) -> list[dict[str, Any]]:
    """Build sorted Neurobagel imaging modality term entries from a BIDS schema."""
    suffix_by_value = get_suffix_lookup(schema)
    terms: dict[str, dict[str, Any]] = {}

    for datatype, datatype_info in schema.rules.files.raw.items():
        if datatype in EXCLUDE_DATATYPES:
            continue

        for group in datatype_info.values():
            for suffix in group["suffixes"]:
                # NOTE: some suffixes are associated with multiple 'groups' within the same datatype (e.g., suffix "meg").
                # Similarly, some suffixes are associated with multiple datatypes,
                # so we keep track of all datatypes in a list and resolve or filter them downstream
                # (list will be unpacked to a str for the final vocab file).
                if suffix in terms:
                    if datatype not in terms[suffix]["data_type"]:
                        terms[suffix]["data_type"].append(datatype)
                else:
                    term = create_vocab_term_for_suffix(
                        suffix, datatype, suffix_by_value
                    )
                    # Exclude suffixes marked as deprecated in their description,
                    # unless explicitly allowlisted
                    is_deprecated = any(
                        deprecation_descriptor in term["description"].lower()
                        for deprecation_descriptor in DEPRECATION_DESCRIPTORS
                    )
                    if (
                        is_deprecated
                        and suffix not in INCLUDE_DEPRECATED_SUFFIXES
                    ):
                        logger.info(f"Skipping deprecated suffix: {suffix}")
                    else:
                        terms[suffix] = term

    single_datatype_terms: list[dict[str, Any]] = []
    for suffix, term in terms.items():
        if len(term["data_type"]) > 1:
            primary_datatype = MULTI_DATATYPE_PRIMARY_MAP.get(suffix)
            if primary_datatype and primary_datatype in term["data_type"]:
                logger.info(
                    f"Resolving multi-datatype suffix '{suffix}' "
                    f"({term['data_type']}) to primary datatype '{primary_datatype}'."
                )
                term["data_type"] = primary_datatype
                single_datatype_terms.append(term)
            else:
                logger.warning(
                    f"Excluding suffix '{suffix}' - appears in multiple datatypes: {term['data_type']}."
                )
        else:
            # Convert from a list to a string since we know there's only one datatype,
            # as expected by the current imaging modality vocab schema
            term["data_type"] = term["data_type"][0]
            single_datatype_terms.append(term)

    # Sort terms first by datatype and then by id to ensure a more stable output order
    single_datatype_terms.sort(
        key=lambda term: (term["data_type"], term["id"])
    )

    # Sanity check for any remaining terms with different suffixes but the same label
    duplicate_labels = get_terms_with_duplicate_labels(single_datatype_terms)
    if duplicate_labels:
        logger.warning(f"{len(duplicate_labels)} duplicated term labels found")
        logger.info(
            f"Duplicate labels:\n{json.dumps(duplicate_labels, indent=2)}"
        )

    return single_datatype_terms


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate standardized terms vocabulary JSON file for BIDS-supported imaging modalities."
    )
    parser.add_argument(
        "community_config_dir",
        type=Path,
        help="Path to a community configuration directory.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    out_file = args.community_config_dir / "imaging_modalities.json"

    schema = bst_schema.load_schema()
    single_datatype_terms = build_imaging_vocab_terms(schema)

    vocab = [
        {
            **VOCAB_METADATA,
            "terms": single_datatype_terms,
        }
    ]

    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(vocab, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
