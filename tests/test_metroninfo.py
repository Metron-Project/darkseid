# ruff: noqa: SLF001, ARG001
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest

from darkseid.metadata.base_handler import XmlError
from darkseid.metadata.comicinfo import ComicInfo
from darkseid.metadata.data_classes import (
    GTIN,
    AgeRatings,
    AlternativeNames,
    Arc,
    Basic,
    Credit,
    InfoSources,
    Links,
    Metadata,
    Notes,
    Price,
    Publisher,
    Role,
    Series,
    Universe,
)
from darkseid.metadata.metroninfo import MetronInfo


@pytest.fixture
def metron_info():
    return MetronInfo()


MINIMAL_METRON_INFO = (
    "<MetronInfo><Publisher><Name>DC Comics</Name></Publisher>"
    "<Series><Name>Batman</Name></Series><Number>1</Number>{credits}</MetronInfo>"
)


@pytest.mark.parametrize(
    "credits_xml",
    [
        pytest.param("", id="no-credits-element"),
        pytest.param("<Credits></Credits>", id="empty-credits-element"),
    ],
)
def test_missing_credits_read_as_empty_list(metron_info, credits_xml):
    """Test that credits are an empty list, not None, when there are none."""
    md = metron_info.metadata_from_string(MINIMAL_METRON_INFO.format(credits=credits_xml))
    assert md.credits == []
    # Converting to ComicInfo used to raise TypeError on None credits.
    xml = ComicInfo().string_from_metadata(md)
    assert "<Series>Batman</Series>" in xml


# Test data fixtures
@pytest.fixture
def sample_xml_bytes():
    return b"""<MetronInfo>
        <Publisher><Name>Marvel</Name></Publisher>
        <Series><Name>Spider-Man</Name></Series>
    </MetronInfo>"""


@pytest.fixture
def complex_metadata():
    """More comprehensive metadata for testing edge cases."""
    metadata = Metadata()
    metadata.info_source = [
        InfoSources("Metron", 12345, primary=True),
        InfoSources("Comic Vine", 67890),
        InfoSources("Grand Comics Database", 999),
    ]
    metadata.publisher = Publisher("Marvel Comics", id_=1, imprint=Basic("Epic", 100))
    metadata.series = Series(
        name="The Amazing Spider-Man",
        sort_name="Amazing Spider-Man, The",
        volume=1,
        format="Single Issue",
        id_=200,
        language="en",
        start_year=1963,
        issue_count=800,
        volume_count=1,
        alternative_names=[
            AlternativeNames("Spidey", 50, "en"),
            AlternativeNames("Spider-Man", 51, "de"),
            AlternativeNames("蜘蛛人", language="zh"),
        ],
    )
    metadata.issue = "1"
    metadata.alternate_number = "1AU"
    metadata.community_rating = Decimal("4.5")
    metadata.rating_count = 150
    metadata.title = "With Great Power..."
    metadata.cover_date = date(1963, 8, 1)
    metadata.store_date = date(1963, 8, 10)
    metadata.page_count = 22
    metadata.summary = "The origin story of Spider-Man"

    # Multiple story arcs
    metadata.story_arcs = [
        Arc("Origin Stories", id_=1, number=1),
        Arc("Spider-Verse", id_=2, number=10),
    ]

    # Rich credit information
    metadata.credits = [
        Credit("Stan Lee", id_=1, role=[Role("Writer", 1), Role("Editor", 2)]),
        Credit("Steve Ditko", id_=2, role=[Role("Artist", 3), Role("Cover Artist", 4)]),
        Credit("Unknown Letterer", role=[Role("Letterer", 5)]),  # No ID
    ]

    # Multiple characters, teams, locations
    metadata.characters = [
        Basic("Spider-Man", 1),
        Basic("Aunt May", 2),
        Basic("Uncle Ben", 3),
        Basic("J. Jonah Jameson"),  # No ID
    ]
    metadata.teams = [Basic("Daily Bugle Staff")]
    metadata.locations = [Basic("New York City", 100), Basic("Queens", 101)]

    # Genres and tags
    metadata.genres = [Basic("Super-Hero", 1), Basic("Action", 2)]
    metadata.tags = [Basic("Origin", 10), Basic("Classic")]

    # Pricing and GTIN
    metadata.prices = [
        Price(Decimal("0.12"), "USD"),
        Price(Decimal("0.15"), "CAD"),
    ]
    metadata.gtin = GTIN(isbn=1234567890123, upc=76194130593600111)

    # Web links
    metadata.web_link = [
        Links("https://example.com/primary", primary=True),
        Links("https://example.com/secondary"),
    ]

    # Additional metadata
    metadata.universes = [Universe(id_=616, name="Marvel Universe", designation="Earth-616")]
    metadata.reprints = [Basic("Amazing Fantasy #15", 999)]
    metadata.collection_title = "Spider-Man Origins"
    metadata.notes = Notes(metron_info="Test note", comic_rack="CR note")
    metadata.age_rating = AgeRatings(metron_info="Everyone")
    metadata.black_and_white = False
    metadata.manga = None
    metadata.is_empty = False
    metadata.modified = datetime(2023, 1, 1, 12, 0, 0, tzinfo=UTC)

    return metadata


# Enhanced _get_root tests
@pytest.mark.parametrize(
    ("xml_input", "expected_root_tag", "description"),
    [
        (b"<MetronInfo></MetronInfo>", "MetronInfo", "basic_xml"),
        (b"<MetronInfo><Test/></MetronInfo>", "MetronInfo", "xml_with_child"),
        ("", "MetronInfo", "empty_string"),
        (None, "MetronInfo", "none_input"),
        (b"", "MetronInfo", "empty_bytes"),
        (b"<MetronInfo version='1.0'></MetronInfo>", "MetronInfo", "xml_with_attributes"),
    ],
)
def test_get_root_comprehensive(metron_info, xml_input, expected_root_tag, description):
    """Test _get_root with various input scenarios."""
    result = metron_info._get_root(xml_input)
    assert result.tag == expected_root_tag


def test_get_root_malformed_xml(metron_info):
    """Test _get_root with malformed XML."""
    malformed_xml = b"<MetronInfo><Unclosed>"
    result = metron_info._get_root(malformed_xml)
    # Should still return a MetronInfo root even with malformed input
    assert result.tag == "MetronInfo"


def test_get_root_no_duplicate_namespace_attributes(metron_info):
    """Regression test for #238.

    Merging metadata into an existing MetronInfo.xml that already declares the
    namespaces (as any file previously written by darkseid would) must not
    produce duplicate xmlns:xsi/xsi:schemaLocation attributes, since ElementTree
    parses xsi:schemaLocation into Clark notation rather than the original
    "xsi:schemaLocation" attribute name.
    """
    existing_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <MetronInfo xmlns:metroninfo="https://metron-project.github.io/docs/metroninfo/schemas/v1.0"
                xmlns:xsd="http://www.w3.org/2001/XMLSchema"
                xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
                xsi:schemaLocation="https://metron-project.github.io/docs/metroninfo/schemas/v1.0 https://raw.githubusercontent.com/Metron-Project/metroninfo/refs/heads/master/schema/v1.0/MetronInfo.xsd">
        <Number>1</Number>
    </MetronInfo>"""

    root = metron_info._get_root(existing_xml)
    serialized = ET.tostring(root, encoding="unicode")

    assert serialized.count("xmlns:xsi=") == 1
    assert serialized.count("xsi:schemaLocation=") == 1
    assert serialized.count("xmlns:metroninfo=") == 1
    assert serialized.count("xmlns:xsd=") == 1


def test_string_from_metadata_merge_no_duplicate_namespace_attributes(
    metron_info, complex_metadata
):
    """Regression test for #238.

    Writing metadata a second time using bytes produced by a first write must
    not introduce duplicate namespace declarations/attributes.
    """
    first_pass = metron_info.string_from_metadata(complex_metadata)
    second_pass = metron_info.string_from_metadata(complex_metadata, first_pass.encode("utf-8"))

    assert second_pass.count("xmlns:xsi=") == 1
    assert second_pass.count("xsi:schemaLocation=") == 1
    assert second_pass.count("xmlns:metroninfo=") == 1
    assert second_pass.count("xmlns:xsd=") == 1


# Enhanced info source validation tests
@pytest.mark.parametrize(
    ("source", "expected", "description"),
    [
        ("Metron", True, "metron_source"),
        ("Comic Vine", True, "comic_vine_source"),
        ("Grand Comics Database", True, "gcd_source"),
        ("Marvel", True, "marvel_source"),
        ("DC", False, "dc_source"),
        ("metron", True, "case_insensitive_metron"),
        ("COMIC VINE", True, "case_insensitive_comic_vine"),
        ("", False, "empty_string"),
        ("InvalidSource", False, "invalid_source"),
        ("Metron Comics", False, "partial_match"),
        ("   Metron   ", True, "whitespace_around_valid"),
        (123, False, "numeric_input"),
        (None, False, "none_input"),
    ],
)
def test_valid_info_source_comprehensive(metron_info, source, expected, description):
    """Comprehensive test for info source validation."""
    result = metron_info._is_valid_info_source(source)
    assert result == expected


# Enhanced series format tests
def test_series_format_edge_cases(metron_info):
    """Test series format normalization edge cases."""
    test_cases = [
        ("TRADE PAPERBACK", "Trade Paperback"),  # All caps
        ("trade paperback", "Trade Paperback"),  # All lowercase
        ("Trade paperback", "Trade Paperback"),  # Mixed case
        ("  Annual  ", "Annual"),  # Whitespace
        ("one-shot", "One-Shot"),  # Hyphenated lowercase
        ("GRAPHIC NOVEL", "Graphic Novel"),  # Multi-word caps
    ]

    for input_val, expected in test_cases:
        result = metron_info._normalize_series_format(input_val)
        assert result == expected, f"Failed for input: {input_val}"


# Enhanced age rating tests
@pytest.mark.parametrize(
    ("rating_input", "expected", "description"),
    [
        (AgeRatings(metron_info="Everyone"), "Everyone", "everyone_rating"),
        (AgeRatings(metron_info="Teen"), "Teen", "teen_rating"),
        (AgeRatings(metron_info="Mature"), "Mature", "mature_rating"),
        (AgeRatings(comic_rack="G"), "Everyone", "comic_rack_g"),
        (AgeRatings(comic_rack="PG"), "Teen", "comic_rack_pg"),
        (AgeRatings(comic_rack="R18+"), "Mature", "comic_rack_r18"),
        (AgeRatings(comic_rack="M"), "Mature", "comic_rack_m"),
        (AgeRatings(comic_rack=" pg "), "Teen", "comic_rack_whitespace"),
        (AgeRatings(comic_rack="NotARating"), None, "unknown_comic_rack_rating"),
        (AgeRatings(metron_info=""), None, "empty_metron_rating"),
        (AgeRatings(comic_rack=""), None, "empty_comic_rack_rating"),
        (AgeRatings(), None, "empty_ratings_object"),
    ],
)
def test_age_rating_comprehensive(metron_info, rating_input, expected, description):
    """Comprehensive age rating normalization tests."""
    result = metron_info._normalize_age_rating(rating_input)
    assert result == expected


# Community rating (v1.1) tests
def test_community_rating_without_count(metron_info):
    """RatingCount should be omitted when no count is given."""
    metadata = Metadata()
    metadata.series = Series(name="Test Series")
    metadata.community_rating = Decimal("3.5")

    root = metron_info._convert_metadata_to_xml(metadata).getroot()

    assert root.find("CommunityRating/AverageRating").text == "3.5"
    assert root.find("CommunityRating/RatingCount") is None


def test_community_rating_absent_when_no_rating(metron_info):
    """CommunityRating element should not be written when there is no rating."""
    metadata = Metadata()
    metadata.series = Series(name="Test Series")
    metadata.rating_count = 10  # A count with no average shouldn't produce the element.

    root = metron_info._convert_metadata_to_xml(metadata).getroot()

    assert root.find("CommunityRating") is None


def test_community_rating_round_trip(metron_info):
    """AverageRating and RatingCount survive a write/read round trip."""
    xml_string = """
    <MetronInfo>
        <Series><Name>Test Series</Name></Series>
        <CommunityRating>
            <AverageRating>4.25</AverageRating>
            <RatingCount>7</RatingCount>
        </CommunityRating>
    </MetronInfo>
    """

    result = metron_info.metadata_from_string(xml_string)

    assert result.community_rating == Decimal("4.25")
    assert result.rating_count == 7


def test_community_rating_missing_rating_count(metron_info):
    """AverageRating without RatingCount parses with rating_count as None."""
    xml_string = """
    <MetronInfo>
        <Series><Name>Test Series</Name></Series>
        <CommunityRating>
            <AverageRating>4.25</AverageRating>
        </CommunityRating>
    </MetronInfo>
    """

    result = metron_info.metadata_from_string(xml_string)

    assert result.community_rating == Decimal("4.25")
    assert result.rating_count is None


# Series EndYear, Status & Summary (v1.2) tests
def test_series_v1_2_fields_round_trip(metron_info, tmp_path):
    """EndYear, Status and Summary validate against the schema and survive a round trip."""
    metadata = Metadata()
    metadata.series = Series(
        name="Justice League",
        start_year=1970,
        end_year=1975,
        status="completed",
        summary="The original run.",
    )

    filename = tmp_path / "MetronInfo.xml"
    metron_info.write_xml(filename, metadata)
    result = metron_info.metadata_from_string(filename.read_text())

    assert result.series.end_year == 1975
    assert result.series.status == "Completed"
    assert result.series.summary == "The original run."


@pytest.mark.parametrize(
    ("start_year", "end_year", "status"),
    [
        (1975, 1970, None),  # EndYear before StartYear
        (1970, 1975, "Ongoing"),  # Ongoing series can't have an EndYear
    ],
)
def test_series_end_year_omitted_when_invalid(metron_info, tmp_path, start_year, end_year, status):
    """An EndYear the schema would reject is dropped rather than failing the write."""
    metadata = Metadata()
    metadata.series = Series(name="Test Series", start_year=start_year, status=status)
    # Set after construction, which Series doesn't validate (e.g. when parsed from XML)
    metadata.series.end_year = end_year

    filename = tmp_path / "MetronInfo.xml"
    metron_info.write_xml(filename, metadata)
    root = ET.fromstring(filename.read_text())  # noqa: S314

    assert root.find("Series/EndYear") is None
    assert root.find("Series/StartYear").text == str(start_year)


def test_series_end_year_checked_against_volume_start_year(metron_info):
    """A volume used as the StartYear is also used to check the EndYear."""
    metadata = Metadata()
    metadata.series = Series(name="Test Series", volume=2016, end_year=2015)

    root = metron_info._convert_metadata_to_xml(metadata).getroot()

    assert root.find("Series/StartYear").text == "2016"
    assert root.find("Series/EndYear") is None


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("Ongoing", "Ongoing"),
        (" hiatus ", "Hiatus"),
        ("CANCELLED", "Cancelled"),
        ("Unknown", None),
        ("", None),
        (None, None),
    ],
)
def test_normalize_series_status(metron_info, status, expected):
    """Series status is matched case-insensitively and unknown values are dropped."""
    assert metron_info._normalize_series_status(status) == expected


def test_series_bcp47_language_round_trip(metron_info, tmp_path):
    """BCP 47 language tags validate against the schema and survive a round trip."""
    metadata = Metadata()
    metadata.series = Series(
        name="Test Series",
        language="pt-BR",
        alternative_names=[
            AlternativeNames("Ang Kagila-gilalas", language="fil"),
            AlternativeNames("蜘蛛人", language="zh-Hant"),
        ],
    )

    filename = tmp_path / "MetronInfo.xml"
    metron_info.write_xml(filename, metadata)
    result = metron_info.metadata_from_string(filename.read_text())

    assert result.series.language == "pt-BR"
    assert [n.language for n in result.series.alternative_names] == ["fil", "zh-Hant"]


def test_series_languages_normalized_on_read(metron_info, caplog):
    """Series and alternative name languages are normalized, and unknown ones dropped."""
    xml = """<?xml version="1.0" encoding="utf-8"?>
    <MetronInfo>
        <Series lang="pt-br">
            <Name>Test Series</Name>
            <AlternativeNames>
                <AlternativeName lang="zh-hant">蜘蛛人</AlternativeName>
                <AlternativeName lang="zz">Unknown</AlternativeName>
            </AlternativeNames>
        </Series>
    </MetronInfo>"""

    result = metron_info.metadata_from_string(xml)

    assert result.series.language == "pt-BR"
    assert [n.language for n in result.series.alternative_names] == ["zh-Hant", None]
    assert "Dropping unknown language: zz" in caplog.text


# XML Conversion Tests
def test_convert_complex_metadata_to_xml(metron_info, complex_metadata):
    """Test XML conversion with complex metadata."""
    result = metron_info._convert_metadata_to_xml(complex_metadata)

    assert isinstance(result, ET.ElementTree)
    root = result.getroot()
    assert root.tag == "MetronInfo"

    # Verify specific elements exist
    assert root.find("Publisher") is not None
    assert root.find("Series") is not None
    assert root.find("Credits") is not None
    assert root.find("Prices") is not None
    assert root.find("AlternativeNumber").text == "1AU"
    assert root.find("CommunityRating/AverageRating").text == "4.5"
    assert root.find("CommunityRating/RatingCount").text == "150"

    # Check for multiple items
    credits_ = root.find("Credits")
    assert len(list(credits_)) >= 3  # Should have multiple credits

    prices = root.find("Prices")
    assert len(list(prices)) == 2  # US and CA prices


def test_convert_minimal_metadata_to_xml(metron_info):
    """Test XML conversion with minimal metadata."""
    minimal_metadata = Metadata()
    minimal_metadata.series = Series(name="Test Series")

    result = metron_info._convert_metadata_to_xml(minimal_metadata)
    assert isinstance(result, ET.ElementTree)
    assert result.getroot().tag == "MetronInfo"


def test_convert_empty_metadata_to_xml(metron_info):
    """Test XML conversion with completely empty metadata."""
    empty_metadata = Metadata()

    result = metron_info._convert_metadata_to_xml(empty_metadata)
    assert isinstance(result, ET.ElementTree)
    assert result.getroot().tag == "MetronInfo"


# String parsing tests
def test_metadata_from_string_with_unicode(metron_info):
    """Test parsing XML with unicode characters."""
    xml_string = """
    <MetronInfo>
        <Series>
            <Name>蜘蛛人</Name>
            <AlternativeNames>
                <AlternativeName lang="zh">蜘蛛侠</AlternativeName>
                <AlternativeName lang="ja">スパイダーマン</AlternativeName>
            </AlternativeNames>
        </Series>
        <Publisher>
            <Name>Marvel Comics</Name>
        </Publisher>
    </MetronInfo>
    """

    result = metron_info.metadata_from_string(xml_string)
    assert result.series.name == "蜘蛛人"
    assert len(result.series.alternative_names) == 2
    assert result.series.alternative_names[0].name == "蜘蛛侠"
    assert result.series.alternative_names[0].language == "zh"


def test_metadata_from_string_malformed_xml(metron_info):
    """Test parsing malformed XML raises XmlError instead of silently swallowing it."""
    malformed_xml = """
    <MetronInfo>
        <Series>
            <Name>Test Series
        </Series>
    </MetronInfo>
    """

    with pytest.raises(XmlError):
        metron_info.metadata_from_string(malformed_xml)


def test_metadata_from_string_empty_elements(metron_info):
    """Test parsing XML with empty elements."""
    xml_string = """
    <MetronInfo>
        <Series>
            <Name></Name>
            <Volume></Volume>
        </Series>
        <Publisher>
            <Name></Name>
        </Publisher>
        <Credits>
        </Credits>
    </MetronInfo>
    """

    result = metron_info.metadata_from_string(xml_string)
    assert isinstance(result, Metadata)
    # Empty names should be handled appropriately


# File I/O tests
def test_write_xml_with_special_characters(metron_info, tmp_path):
    """Test writing XML with special characters and unicode."""
    metadata = Metadata()
    metadata.series = Series(name="Test & Special <Characters>")
    metadata.publisher = Publisher("Marvel Comics™")
    metadata.summary = "Story with special chars: <>&\"'"

    filename = tmp_path / "special_chars.xml"
    metron_info.write_xml(filename, metadata)

    assert filename.exists()

    # Verify the file can be read back
    result = metron_info.read_xml(filename)
    assert result.series.name == "Test & Special <Characters>"
    assert result.publisher.name == "Marvel Comics™"


def test_write_xml_creates_directory(metron_info, tmp_path):
    """Test that write_xml creates directories if they don't exist."""
    nested_path = tmp_path / "nested" / "dir" / "test.xml"

    metadata = Metadata()
    metadata.series = Series(name="Test Series")

    metron_info.write_xml(nested_path, metadata)
    assert nested_path.exists()


def test_read_xml_file_not_found(metron_info, tmp_path):
    """Test reading non-existent XML file."""
    non_existent = tmp_path / "does_not_exist.xml"

    with pytest.raises(FileNotFoundError):
        metron_info.read_xml(non_existent)


def test_read_xml_invalid_xml_file(metron_info, tmp_path):
    """Test reading file with invalid XML raises XmlError instead of silently swallowing it."""
    invalid_xml_file = tmp_path / "invalid.xml"
    with Path.open(invalid_xml_file, "w") as f:
        f.write("This is not XML content")

    with pytest.raises(XmlError):
        metron_info.read_xml(invalid_xml_file)


def test_round_trip_xml_conversion(metron_info, complex_metadata, tmp_path):
    """Test writing and reading back complex metadata."""
    filename = tmp_path / "roundtrip_test.xml"

    # Write metadata to file
    metron_info.write_xml(filename, complex_metadata)

    # Read it back
    result = metron_info.read_xml(filename)

    # Verify key fields are preserved
    assert result.series.name == complex_metadata.series.name
    assert result.publisher.name == complex_metadata.publisher.name
    assert len(result.credits) == len(complex_metadata.credits)
    assert len(result.characters) == len(complex_metadata.characters)
    assert result.cover_date == complex_metadata.cover_date
    assert result.alternate_number == complex_metadata.alternate_number
    assert result.community_rating == complex_metadata.community_rating
    assert result.rating_count == complex_metadata.rating_count


# Performance and edge case tests
def test_large_metadata_performance(metron_info, tmp_path):
    """Test performance with large metadata sets."""
    large_metadata = Metadata()
    large_metadata.series = Series(name="Large Test Series")

    # Add many characters, teams, etc.
    large_metadata.characters = [Basic(f"Character {i}", i) for i in range(100)]
    large_metadata.teams = [Basic(f"Team {i}", i) for i in range(50)]
    large_metadata.locations = [Basic(f"Location {i}", i) for i in range(30)]
    large_metadata.genres = [Basic(f"Genre {i}", i) for i in range(20)]
    large_metadata.tags = [Basic(f"Tag {i}", i) for i in range(40)]

    filename = tmp_path / "large_metadata.xml"

    # Should complete without issues
    metron_info.write_xml(filename, large_metadata)
    result = metron_info.read_xml(filename)

    assert len(result.characters) == 100
    assert len(result.teams) == 50


def test_xml_with_mixed_content(metron_info):
    """Test parsing XML with mixed content patterns."""
    xml_string = """
    <MetronInfo>
        <Series id="123">
            <Name>Mixed Content Series</Name>
            <Volume>1</Volume>
            Some random text that shouldn't break parsing
            <Format>Single Issue</Format>
        </Series>
        <Publisher>Marvel</Publisher>
        <!-- This is a comment -->
        <Credits>
            <Credit>
                <Creator>Test Creator</Creator>
                <Roles>
                    <Role>Writer</Role>
                    <Role>Artist</Role>
                </Roles>
            </Credit>
        </Credits>
    </MetronInfo>
    """

    result = metron_info.metadata_from_string(xml_string)
    assert result.series.name == "Mixed Content Series"
    assert result.series.volume == 1
    assert result.series.format == "Single Issue"
    assert len(result.credits) == 1
    assert len(result.credits[0].role) == 2


# Validation and error handling tests
def test_metadata_validation_edge_cases(metron_info):
    """Test various validation scenarios."""
    # Test with None values
    result = metron_info._is_valid_info_source(None)
    assert result is False

    # Test with empty age rating
    result = metron_info._normalize_age_rating(None)
    assert result is None

    # Test with invalid format
    result = metron_info._normalize_series_format("NotAValidFormat")
    assert result is None


# Property-based testing helpers
def generate_valid_series_formats():
    """Generate valid series format test cases."""
    valid_formats = [
        "Annual",
        "Digital Chapter",
        "Graphic Novel",
        "Hardcover",
        "Limited Series",
        "Omnibus",
        "One-Shot",
        "Single Issue",
        "Trade Paperback",
    ]

    test_cases = []
    for fmt in valid_formats:
        test_cases.extend(
            [
                (fmt, fmt),  # Exact match
                (fmt.upper(), fmt),  # Uppercase
                (fmt.lower(), fmt),  # Lowercase
                (f"  {fmt}  ", fmt),  # With whitespace
            ]
        )

    return test_cases


@pytest.mark.parametrize(("input_format", "expected"), generate_valid_series_formats())
def test_all_valid_series_formats(metron_info, input_format, expected):
    """Test all valid series formats with various casings."""
    result = metron_info._normalize_series_format(input_format)
    assert result == expected


# Integration test
def test_full_workflow_integration(metron_info, tmp_path):
    """Test complete workflow from creation to file I/O."""
    # Create metadata
    metadata = Metadata()
    metadata.series = Series(name="Integration Test", volume=1)
    metadata.publisher = Publisher("Test Publisher")
    metadata.issue = "1"
    metadata.cover_date = date(2023, 1, 1)

    # Convert to XML
    xml_tree = metron_info._convert_metadata_to_xml(metadata)
    assert xml_tree is not None

    # Write to file
    filename = tmp_path / "integration_test.xml"
    metron_info.write_xml(filename, metadata)
    assert filename.exists()

    # Read back from file
    result = metron_info.read_xml(filename)
    assert result.series.name == "Integration Test"
    assert result.publisher.name == "Test Publisher"

    # Convert to string and parse
    with Path.open(filename) as f:
        xml_content = f.read()

    string_result = metron_info.metadata_from_string(xml_content)
    assert string_result.series.name == "Integration Test"


def test_set_date_element_formats_and_replaces():
    """Test dates are written as YYYY-MM-DD, replacing any existing value."""
    root = ET.Element("root")
    ET.SubElement(root, "CoverDate").text = "1999-01-01"

    MetronInfo._set_date_element(root, "CoverDate", date(2024, 3, 5))

    assert [e.text for e in root.findall("CoverDate")] == ["2024-03-05"]


def test_set_date_element_none_removes():
    """Test a None date removes the element."""
    root = ET.Element("root")
    ET.SubElement(root, "CoverDate").text = "1999-01-01"

    MetronInfo._set_date_element(root, "CoverDate", None)

    assert root.find("CoverDate") is None


def test_set_date_element_skips_years_before_1900():
    """Test a pre-1900 date is not written."""
    root = ET.Element("root")
    MetronInfo._set_date_element(root, "CoverDate", date(1899, 12, 31))
    assert root.find("CoverDate") is None


def test_set_date_element_pre_1900_removes_existing_element():
    """Test a skipped pre-1900 date removes the old element instead of keeping it."""
    root = ET.Element("root")
    ET.SubElement(root, "StoreDate").text = "1999-01-01"

    MetronInfo._set_date_element(root, "StoreDate", date(1850, 1, 1))

    assert root.find("StoreDate") is None


def test_rewrite_with_pre_1900_dates_drops_stale_dates(metron_info):
    """Test rewriting existing XML doesn't keep dates the metadata no longer has."""
    existing = b"""<MetronInfo>
        <Series><Name>Test Series</Name></Series>
        <CoverDate>1999-01-01</CoverDate>
        <StoreDate>1999-01-15</StoreDate>
    </MetronInfo>"""
    metadata = Metadata()
    metadata.series = Series(name="Test Series")
    metadata.cover_date = date(1899, 12, 31)
    metadata.store_date = date(1850, 6, 1)

    result = metron_info.metadata_from_string(metron_info.string_from_metadata(metadata, existing))

    assert result.cover_date is None
    assert result.store_date is None


@pytest.mark.parametrize("bad_price", ["n/a", "$3.99", " "])
def test_invalid_price_is_skipped(bad_price):
    """An unparsable price is dropped without losing the rest of the metadata."""
    xml = (
        "<MetronInfo><Series><Name>Foo</Name></Series><Prices>"
        f'<Price country="US">{bad_price}</Price><Price country="CA">4.99</Price>'
        "</Prices></MetronInfo>"
    )

    metadata = MetronInfo().metadata_from_string(xml)

    assert metadata.series.name == "Foo"
    assert metadata.prices == [Price(Decimal("4.99"), "CAD")]


def test_write_xml_fails_when_schema_is_unavailable(metron_info, tmp_path):
    """Nothing is written when the metadata can't be validated."""
    filename = tmp_path / "MetronInfo.xml"
    with (
        patch("darkseid.metadata.metroninfo.ValidateMetadata.load_schema", return_value=None),
        pytest.raises(XmlError, match="could not be loaded"),
    ):
        metron_info.write_xml(filename, Metadata(series=Series("Foo")))
    assert not filename.exists()
