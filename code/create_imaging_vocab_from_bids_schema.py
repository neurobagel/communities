import argparse
import json
import logging
import re
from collections import defaultdict
from pathlib import Path

import bidsschematools as bst
import bidsschematools.schema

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
# INCLUDE_DATATYPES = ["anat", "dwi", "eeg", "emg", "func", "ieeg", "meg", "mrs", "nirs", "perf", "pet"]
EXCLUDE_DATATYPES = [
    "beh",
    "channels",
    "events",
    "fmap",
    "micr",
    "motion",
    "photo",
    "task",
]
DEPRECATION_DESCRIPTORS = ["deprecated", "replaced", "**change:**"]

# Define pattern for Markdown links to the root directory of the BIDS specification
# (which will not resolve here since it is a placeholder)
# so we can strip it later
SPEC_ROOT_LINK_REGEX = re.compile(r"\[([^\]]+)\]\(SPEC_ROOT[^)]*\)")

schema = bst.schema.load_schema()


def clean_suffix_description_formatting(text: str) -> str:
    """Replace Markdown links to the BIDS SPEC_ROOT with just their link text and unwrap hard line breaks."""
    text = SPEC_ROOT_LINK_REGEX.sub(r"\1", text)
    return text.strip().replace("\n", " ")


def create_vocab_term_for_suffix(suffix: str, datatype: str) -> dict:
    """Create a Neurobagel vocabulary entry for a given BIDS suffix."""
    bids_suffix_info = schema.objects.suffixes[suffix].to_dict()

    # If id is in legacy NIDM terms, use the legacy label and id for now
    if suffix in LEGACY_NIDM_TERMS:
        legacy_term = LEGACY_NIDM_TERMS[suffix]
        term_id = legacy_term["id"]
        term_name = legacy_term["name"]
    else:
        term_id = suffix
        term_name = bids_suffix_info["display_name"]

    return {
        "id": term_id,
        "name": term_name,
        # TODO: Once https://github.com/neurobagel/planning/issues/329 is addressed,
        # can consider removing 'abbreviation' since it will be the same as the 'id'
        "abbreviation": suffix,
        "description": clean_suffix_description_formatting(
            schema.objects.suffixes[suffix].description
        ),
        # Some suffixes are associated with multiple datatypes (e.g., "sbref"),
        # we will filter these out and unpack the list to a string for the final JSON later
        "data_type": [datatype],
    }


def get_terms_with_duplicate_labels(terms: list) -> dict:
    """
    Find terms with duplicate labels (case-insensitive) and return a dictionary of the
    duplicated label to all terms that share it.
    """
    terms_by_label = defaultdict(list)

    for term in terms:
        key = term["name"].casefold()
        terms_by_label[key].append(term)

    return {
        label: terms
        for label, terms in terms_by_label.items()
        if len(terms) > 1
    }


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

    terms = {}
    for datatype, datatype_info in schema.rules.files.raw.items():
        if datatype in EXCLUDE_DATATYPES:
            continue

        for group in datatype_info.values():
            for suffix in group["suffixes"]:
                # NOTE: some suffixes are associated with multiple 'groups' within the same datatype (e.g., suffix "meg")
                # Similarly, some suffixes are associated with multiple datatypes,
                # so we keep track of all the datatypes in a list and then use it for duplicate detection downstream
                # (list will be unpacked to a str for the final vocab file).
                if suffix in terms:
                    if datatype not in terms[suffix]["data_type"]:
                        terms[suffix]["data_type"].append(datatype)
                else:
                    term = create_vocab_term_for_suffix(suffix, datatype)
                    # Exclude suffixes marked as deprecated in their description, to help avoid terms with duplicate labels
                    if any(
                        deprecation_descriptor in term["description"].lower()
                        for deprecation_descriptor in DEPRECATION_DESCRIPTORS
                    ):
                        logger.info(f"Skipping deprecated suffix: {suffix}")
                    else:
                        terms[suffix] = term

    single_datatype_terms = []
    for suffix, term in terms.items():
        if len(term["data_type"]) > 1:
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
