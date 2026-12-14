import json
import re
from pathlib import Path

import bidsschematools.schema as bst_schema
import pytest
from create_imaging_vocab_from_bids_schema import (
    LEGACY_NIDM_TERMS,
    VOCAB_METADATA,
    build_imaging_vocab_terms,
    get_suffix_lookup,
    get_terms_with_duplicate_labels,
)

# Matches the local-ID half of Neurobagel's STANDARDIZED_IDENTIFIER_REGEX
LOCAL_ID_REGEX = re.compile(r"^[a-zA-Z0-9_][a-zA-Z0-9_-]*$")

IMAGING_MODALITIES_PATH = (
    Path(__file__).resolve().parents[1]
    / "configs"
    / "Neurobagel"
    / "imaging_modalities.json"
)

# Raw imaging suffixes observed across https://github.com/bids-standard/bids-examples
BIDS_EXAMPLES_IMAGING_SUFFIXES = {
    # anat
    "FLAIR": "anat",
    "FLASH": "anat",
    "IRT1": "anat",
    "MEGRE": "anat",
    "MESE": "anat",
    "MP2RAGE": "anat",
    "MPM": "anat",
    "MTS": "anat",
    "T1map": "anat",
    "T1w": "anat",
    "T2starw": "anat",
    "T2w": "anat",
    "UNIT1": "anat",
    "VFA": "anat",
    "defacemask": "anat",
    "inplaneT2": "anat",
    # dwi
    "ADC": "dwi",
    "FA": "dwi",
    "S0map": "dwi",
    "colFA": "dwi",
    "dwi": "dwi",
    "expADC": "dwi",
    "trace": "dwi",
    # eeg / emg / ieeg / meg / nirs
    "eeg": "eeg",
    "emg": "emg",
    "ieeg": "ieeg",
    "headshape": "meg",
    "meg": "meg",
    "nirs": "nirs",
    # fmap
    "RB1COR": "fmap",
    "TB1AFI": "fmap",
    "TB1DAM": "fmap",
    "TB1EPI": "fmap",
    "TB1SRGE": "fmap",
    "TB1TFL": "fmap",
    "TB1map": "fmap",
    "epi": "fmap",
    "fieldmap": "fmap",
    "magnitude": "fmap",
    "magnitude1": "fmap",
    "magnitude2": "fmap",
    "phasediff": "fmap",
    # func
    "bold": "func",
    "sbref": "func",
    # micr
    "SEM": "micr",
    "SPIM": "micr",
    "XPCT": "micr",
    # mrs
    "mrsi": "mrs",
    "mrsref": "mrs",
    "svs": "mrs",
    # perf
    "asl": "perf",
    "aslcontext": "perf",
    "asllabeling": "perf",
    "m0scan": "perf",
    # pet
    "blood": "pet",
    "pet": "pet",
}


@pytest.fixture(scope="module")
def schema():
    return bst_schema.load_schema()


@pytest.fixture(scope="module")
def generated_terms(schema):
    return build_imaging_vocab_terms(schema)


def test_suffix_lookup_maps_mismatched_schema_key_to_value(schema):
    """Suffixes whose schema key differs from their filename value resolve by value."""
    suffix_by_value = get_suffix_lookup(schema)
    assert "2PE" in suffix_by_value
    assert suffix_by_value["2PE"]["display_name"] == (
        "2-photon excitation microscopy"
    )


def test_legacy_nidm_terms_preserved(generated_terms):
    """Existing NIDM term IDs and labels stay intact for backwards compatibility."""
    by_abbr = {term["abbreviation"]: term for term in generated_terms}

    for suffix, expected in LEGACY_NIDM_TERMS.items():
        assert suffix in by_abbr
        assert by_abbr[suffix]["id"] == expected["id"]
        assert by_abbr[suffix]["name"] == expected["name"]

    assert by_abbr["dwi"]["data_type"] == "dwi"


def test_all_bids_examples_imaging_suffixes_present(generated_terms):
    """All raw imaging suffixes from bids-examples are recognized with expected data_type."""
    by_abbr = {term["abbreviation"]: term for term in generated_terms}

    for suffix, expected_datatype in BIDS_EXAMPLES_IMAGING_SUFFIXES.items():
        assert suffix in by_abbr, f"Missing bids-examples suffix: {suffix}"
        assert by_abbr[suffix]["data_type"] == expected_datatype


def test_excluded_suffixes_absent(generated_terms):
    """Non-imaging, non-allowlisted deprecated, and unmapped multi-datatype suffixes stay excluded."""
    abbreviations = {term["abbreviation"] for term in generated_terms}
    excluded = {
        "beh",
        "channels",
        "coordsystem",
        "electrodes",
        "events",
        "motion",
        "noRF",
        "optodes",
        "PD",
        "phase",
        "photo",
        "physio",
        "physioevents",
        "stim",
        "T2star",
    }
    assert abbreviations.isdisjoint(excluded)


def test_terms_have_unique_ids_abbreviations_and_labels(generated_terms):
    """Every generated term has unique id, abbreviation, label, valid local ID, and string data_type."""
    ids = [term["id"] for term in generated_terms]
    abbreviations = [term["abbreviation"] for term in generated_terms]

    assert len(ids) == len(set(ids))
    assert len(abbreviations) == len(set(abbreviations))
    assert get_terms_with_duplicate_labels(generated_terms) == {}

    for term in generated_terms:
        assert LOCAL_ID_REGEX.match(
            term["id"]
        ), f"Invalid term id: {term['id']}"
        assert isinstance(term["data_type"], str) and term["data_type"]
        assert not term["description"].endswith("\n")


def test_committed_imaging_modalities_json_is_up_to_date(generated_terms):
    """Committed imaging_modalities.json matches the output of the generator script."""
    committed = json.loads(IMAGING_MODALITIES_PATH.read_text(encoding="utf-8"))
    expected = [{**VOCAB_METADATA, "terms": generated_terms}]
    assert committed == expected
