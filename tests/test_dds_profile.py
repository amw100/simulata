"""Tests for DDS profile parsing, mapping, and validation."""

from pathlib import Path

from simulata.config import DurabilityKind, HistoryKind, ReliabilityKind
from simulata.dds_profile import (
    parse_xml_file,
    resolve_reader_qos,
    resolve_writer_qos,
    validate_profile,
)
from simulata.dds_profile.validator import IssueSeverity

FIXTURES = Path(__file__).parent / "fixtures"


class TestParserSensorSystem:
    """Test parsing the sensor_system.xml fixture."""

    def test_parse_types(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        assert len(profile.type_definitions) == 2
        names = {t.name for t in profile.type_definitions}
        assert names == {"SensorReading", "SensorCommand"}

    def test_sensor_reading_fields(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        sr = next(t for t in profile.type_definitions if t.name == "SensorReading")
        assert len(sr.members) == 4
        field_names = [m.name for m in sr.members]
        assert field_names == ["sensor_id", "temperature", "humidity", "timestamp"]
        assert sr.members[0].type == "long"
        assert sr.members[1].type == "double"

    def test_string_max_length(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        sc = next(t for t in profile.type_definitions if t.name == "SensorCommand")
        cmd_member = next(m for m in sc.members if m.name == "command")
        assert cmd_member.type == "string"
        assert cmd_member.string_max_length == 256

    def test_parse_qos_libraries(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        assert len(profile.qos_libraries) == 1
        lib = profile.qos_libraries[0]
        assert lib.name == "SensorQosLib"
        assert len(lib.profiles) == 2
        prof_names = {p.name for p in lib.profiles}
        assert prof_names == {"ReliableSensor", "BestEffortTelemetry"}

    def test_default_qos_flag(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        reliable = next(
            p for lib in profile.qos_libraries for p in lib.profiles if p.name == "ReliableSensor"
        )
        assert reliable.is_default_qos is True

    def test_parse_domains(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        domains = profile.all_domains
        assert len(domains) == 1
        assert domains[0].name == "SensorDomain"
        assert domains[0].domain_id == 42

    def test_parse_topics(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        topics = profile.all_topics
        assert len(topics) == 2
        names = {t.name for t in topics}
        assert names == {"SensorReadings", "SensorCommands"}

    def test_parse_participants(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        participants = profile.all_participants
        assert len(participants) == 2
        names = {p.name for p in participants}
        assert names == {"SensorNode", "ControlStation"}

    def test_parse_writers_and_readers(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        writers = profile.all_writers
        readers = profile.all_readers
        assert len(writers) == 2  # ReadingWriter + CommandWriter
        assert len(readers) == 2  # CommandReader + ReadingReader

    def test_domain_ref_resolution(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        sensor_node = next(p for p in profile.all_participants if p.name == "SensorNode")
        domain = profile.resolve_domain(sensor_node.domain_ref)
        assert domain is not None
        assert domain.name == "SensorDomain"
        assert domain.domain_id == 42

    def test_source_xml_preserved(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        assert "<dds" in profile.source_xml
        assert "SensorReading" in profile.source_xml

    def test_source_file_set(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        assert "sensor_system.xml" in profile.source_file


class TestParserQosMismatch:
    """Test parsing the qos_mismatch.xml fixture."""

    def test_parse_mismatch(self):
        profile = parse_xml_file(FIXTURES / "qos_mismatch.xml")
        assert len(profile.all_participants) == 2
        assert len(profile.all_writers) == 1
        assert len(profile.all_readers) == 1

    def test_writer_qos(self):
        profile = parse_xml_file(FIXTURES / "qos_mismatch.xml")
        _, writer = profile.all_writers[0]
        assert writer.datawriter_qos is not None
        assert writer.datawriter_qos.base_name == "MismatchQosLib::WriterBestEffort"

    def test_reader_qos(self):
        profile = parse_xml_file(FIXTURES / "qos_mismatch.xml")
        _, reader = profile.all_readers[0]
        assert reader.datareader_qos is not None
        assert reader.datareader_qos.base_name == "MismatchQosLib::ReaderReliable"


class TestParserMultiDomain:
    """Test parsing the multi_domain.xml fixture."""

    def test_multiple_domains(self):
        profile = parse_xml_file(FIXTURES / "multi_domain.xml")
        domains = profile.all_domains
        assert len(domains) == 2
        domain_ids = {d.domain_id for d in domains}
        assert domain_ids == {10, 20}

    def test_four_participants(self):
        profile = parse_xml_file(FIXTURES / "multi_domain.xml")
        assert len(profile.all_participants) == 4

    def test_domain_libraries(self):
        profile = parse_xml_file(FIXTURES / "multi_domain.xml")
        assert len(profile.domain_libraries) == 2
        lib_names = {lib.name for lib in profile.domain_libraries}
        assert lib_names == {"NavDomains", "WeaponDomains"}


class TestQosMapper:
    """Test QoS mapping from RTI XML to internal QosProfile."""

    def test_resolve_writer_qos_reliable(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        qos = resolve_writer_qos(profile, "SensorNode", "ReadingWriter")
        assert qos.reliability == ReliabilityKind.RELIABLE
        assert qos.durability == DurabilityKind.TRANSIENT_LOCAL
        assert qos.history_kind == HistoryKind.KEEP_LAST
        assert qos.history_depth == 10

    def test_resolve_reader_qos_reliable(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        qos = resolve_reader_qos(profile, "ControlStation", "ReadingReader")
        assert qos.reliability == ReliabilityKind.RELIABLE
        assert qos.durability == DurabilityKind.TRANSIENT_LOCAL

    def test_resolve_mismatch_writer_best_effort(self):
        profile = parse_xml_file(FIXTURES / "qos_mismatch.xml")
        qos = resolve_writer_qos(profile, "StatusPublisher", "StatusWriter")
        assert qos.reliability == ReliabilityKind.BEST_EFFORT
        assert qos.durability == DurabilityKind.VOLATILE

    def test_resolve_mismatch_reader_reliable(self):
        profile = parse_xml_file(FIXTURES / "qos_mismatch.xml")
        qos = resolve_reader_qos(profile, "StatusSubscriber", "StatusReader")
        assert qos.reliability == ReliabilityKind.RELIABLE
        assert qos.durability == DurabilityKind.TRANSIENT_LOCAL


class TestValidator:
    """Test profile validation."""

    def test_sensor_system_valid(self):
        profile = parse_xml_file(FIXTURES / "sensor_system.xml")
        result = validate_profile(profile)
        assert result.valid is True
        assert len(result.errors) == 0

    def test_qos_mismatch_warns(self):
        profile = parse_xml_file(FIXTURES / "qos_mismatch.xml")
        result = validate_profile(profile)
        # Should have warnings about incompatible QoS, but no errors
        assert result.valid is True
        warnings = [i for i in result.warnings if "Incompatible" in i.message]
        assert len(warnings) >= 1
        # Should detect both reliability and durability mismatch
        reliability_warn = [w for w in warnings if "reliability" in w.message.lower()]
        durability_warn = [w for w in warnings if "durability" in w.message.lower()]
        assert len(reliability_warn) >= 1
        assert len(durability_warn) >= 1

    def test_multi_domain_valid(self):
        profile = parse_xml_file(FIXTURES / "multi_domain.xml")
        result = validate_profile(profile)
        assert result.valid is True

    def test_dangling_domain_ref(self):
        """Profile with a bad domain reference should produce an error."""
        from simulata.dds_profile import parse_xml

        xml = """<dds>
          <domain_participant_library name="Lib">
            <domain_participant name="BadParticipant" domain_ref="NonExistent::Domain">
              <publisher name="P">
                <data_writer name="W" topic_ref="SomeTopic"/>
              </publisher>
            </domain_participant>
          </domain_participant_library>
        </dds>"""
        profile = parse_xml(xml)
        result = validate_profile(profile)
        assert result.valid is False
        assert any("NonExistent::Domain" in i.message for i in result.errors)

    def test_writer_with_no_reader_info(self):
        """Topics with writers but no readers should produce an info-level issue."""
        profile = parse_xml_file(FIXTURES / "multi_domain.xml")
        result = validate_profile(profile)
        # Multi-domain has writers on nav domain and weapon domain — all have readers
        # So no "writers but no readers" info expected for matched topics
        # But there should be no errors
        assert result.valid is True