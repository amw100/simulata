"""Parse RTI Connext DDS XML Application Creation files into DdsProfile models."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from simulata.dds_profile.models import (
    DataReaderDef,
    DataWriterDef,
    DdsProfile,
    DomainDef,
    DomainLibrary,
    DomainParticipantLibrary,
    EndpointQos,
    ParticipantDef,
    PublisherDef,
    QosLibrary,
    QosProfileDef,
    RegisteredType,
    SubscriberDef,
    TopicDef,
    TypeDef,
    TypeMember,
)


def parse_xml_file(path: str | Path) -> DdsProfile:
    """Parse an RTI DDS XML file from disk."""
    path = Path(path)
    xml_content = path.read_text(encoding="utf-8")
    profile = parse_xml(xml_content)
    profile.source_file = str(path)
    if not profile.name:
        profile.name = path.stem
    return profile


def parse_xml(xml_content: str) -> DdsProfile:
    """Parse RTI DDS XML content string into a DdsProfile."""
    root = ET.fromstring(xml_content)
    profile = DdsProfile(source_xml=xml_content)

    for child in root:
        tag = _strip_ns(child.tag)
        if tag == "types":
            profile.type_definitions.extend(_parse_types(child))
        elif tag == "qos_library":
            profile.qos_libraries.append(_parse_qos_library(child))
        elif tag == "domain_library":
            profile.domain_libraries.append(_parse_domain_library(child))
        elif tag == "domain_participant_library":
            profile.participant_libraries.append(_parse_participant_library(child))

    return profile


# ── Type parsing ────────────────────────────────────────────────────────────


def _parse_types(types_elem: ET.Element) -> list[TypeDef]:
    result = []
    for child in types_elem:
        tag = _strip_ns(child.tag)
        if tag == "struct":
            result.append(_parse_struct(child))
        elif tag == "union":
            result.append(
                TypeDef(name=child.get("name", ""), kind="union")
            )
        elif tag == "enum":
            result.append(
                TypeDef(name=child.get("name", ""), kind="enum")
            )
    return result


def _parse_struct(struct_elem: ET.Element) -> TypeDef:
    members = []
    for member_elem in struct_elem:
        if _strip_ns(member_elem.tag) == "member":
            m = TypeMember(
                name=member_elem.get("name", ""),
                type=member_elem.get("type", ""),
                key=member_elem.get("key", "false").lower() == "true",
            )
            max_len = member_elem.get("stringMaxLength")
            if max_len is not None:
                m.string_max_length = int(max_len)
            members.append(m)
    return TypeDef(
        name=struct_elem.get("name", ""),
        kind="struct",
        members=members,
    )


# ── QoS parsing ────────────────────────────────────────────────────────────


def _parse_qos_library(lib_elem: ET.Element) -> QosLibrary:
    profiles = []
    for child in lib_elem:
        if _strip_ns(child.tag) == "qos_profile":
            profiles.append(_parse_qos_profile(child))
    return QosLibrary(name=lib_elem.get("name", ""), profiles=profiles)


def _parse_qos_profile(profile_elem: ET.Element) -> QosProfileDef:
    prof = QosProfileDef(
        name=profile_elem.get("name", ""),
        is_default_qos=profile_elem.get("is_default_qos", "false").lower() == "true",
        base_name=profile_elem.get("base_name"),
    )
    for child in profile_elem:
        tag = _strip_ns(child.tag)
        if tag == "datawriter_qos":
            prof.datawriter_qos = _parse_endpoint_qos(child)
        elif tag == "datareader_qos":
            prof.datareader_qos = _parse_endpoint_qos(child)
        elif tag == "topic_qos":
            prof.topic_qos = _parse_endpoint_qos(child)
    return prof


def _parse_endpoint_qos(qos_elem: ET.Element) -> EndpointQos:
    qos = EndpointQos(base_name=qos_elem.get("base_name"))

    for child in qos_elem:
        tag = _strip_ns(child.tag)
        if tag == "reliability":
            qos.reliability_kind = _get_child_text(child, "kind")
        elif tag == "durability":
            qos.durability_kind = _get_child_text(child, "kind")
        elif tag == "history":
            qos.history_kind = _get_child_text(child, "kind")
            depth_text = _get_child_text(child, "depth")
            if depth_text:
                qos.history_depth = int(depth_text)
        elif tag == "deadline":
            period = child.find("period")
            if period is not None:
                sec = period.get("sec")
                nanosec = period.get("nanosec")
                if sec:
                    qos.deadline_period_sec = float(sec)
                if nanosec:
                    qos.deadline_period_nanosec = int(nanosec)
        elif tag == "lifespan":
            duration = child.find("duration")
            if duration is not None:
                sec = duration.get("sec")
                nanosec = duration.get("nanosec")
                if sec:
                    qos.lifespan_duration_sec = float(sec)
                if nanosec:
                    qos.lifespan_duration_nanosec = int(nanosec)
        elif tag == "ownership":
            qos.ownership_kind = _get_child_text(child, "kind")
        elif tag == "ownership_strength":
            val = _get_child_text(child, "value")
            if val:
                qos.ownership_strength = int(val)
        elif tag == "liveliness":
            qos.liveliness_kind = _get_child_text(child, "kind")
            lease = child.find("lease_duration")
            if lease is not None:
                sec = lease.get("sec")
                nanosec = lease.get("nanosec")
                if sec:
                    qos.liveliness_lease_sec = float(sec)
                if nanosec:
                    qos.liveliness_lease_nanosec = int(nanosec)
        elif tag == "destination_order":
            qos.destination_order_kind = _get_child_text(child, "kind")
        else:
            # Preserve unknown QoS policies
            qos.raw_extras[tag] = _elem_to_dict(child)

    return qos


# ── Domain parsing ──────────────────────────────────────────────────────────


def _parse_domain_library(lib_elem: ET.Element) -> DomainLibrary:
    domains = []
    for child in lib_elem:
        if _strip_ns(child.tag) == "domain":
            domains.append(_parse_domain(child))
    return DomainLibrary(name=lib_elem.get("name", ""), domains=domains)


def _parse_domain(domain_elem: ET.Element) -> DomainDef:
    domain = DomainDef(
        name=domain_elem.get("name", ""),
        domain_id=int(domain_elem.get("domain_id", "0")),
    )
    for child in domain_elem:
        tag = _strip_ns(child.tag)
        if tag == "register_type":
            domain.registered_types.append(
                RegisteredType(
                    name=child.get("name", ""),
                    type_ref=child.get("type_ref", ""),
                )
            )
        elif tag == "topic":
            topic_qos_base = None
            topic_qos_elem = child.find("topic_qos")
            if topic_qos_elem is not None:
                topic_qos_base = topic_qos_elem.get("base_name")
            domain.topics.append(
                TopicDef(
                    name=child.get("name", ""),
                    register_type_ref=child.get("register_type_ref", ""),
                    topic_qos_base_name=topic_qos_base,
                )
            )
    return domain


# ── Participant parsing ─────────────────────────────────────────────────────


def _parse_participant_library(lib_elem: ET.Element) -> DomainParticipantLibrary:
    participants = []
    for child in lib_elem:
        if _strip_ns(child.tag) == "domain_participant":
            participants.append(_parse_participant(child))
    return DomainParticipantLibrary(
        name=lib_elem.get("name", ""),
        participants=participants,
    )


def _parse_participant(part_elem: ET.Element) -> ParticipantDef:
    participant = ParticipantDef(
        name=part_elem.get("name", ""),
        domain_ref=part_elem.get("domain_ref", ""),
    )
    for child in part_elem:
        tag = _strip_ns(child.tag)
        if tag == "publisher":
            participant.publishers.append(_parse_publisher(child))
        elif tag == "subscriber":
            participant.subscribers.append(_parse_subscriber(child))
    return participant


def _parse_publisher(pub_elem: ET.Element) -> PublisherDef:
    writers = []
    for child in pub_elem:
        if _strip_ns(child.tag) == "data_writer":
            writers.append(_parse_data_writer(child))
    return PublisherDef(name=pub_elem.get("name", ""), data_writers=writers)


def _parse_subscriber(sub_elem: ET.Element) -> SubscriberDef:
    readers = []
    for child in sub_elem:
        if _strip_ns(child.tag) == "data_reader":
            readers.append(_parse_data_reader(child))
    return SubscriberDef(name=sub_elem.get("name", ""), data_readers=readers)


def _parse_data_writer(writer_elem: ET.Element) -> DataWriterDef:
    qos = None
    for child in writer_elem:
        if _strip_ns(child.tag) == "datawriter_qos":
            qos = _parse_endpoint_qos(child)
    return DataWriterDef(
        name=writer_elem.get("name", ""),
        topic_ref=writer_elem.get("topic_ref", ""),
        datawriter_qos=qos,
    )


def _parse_data_reader(reader_elem: ET.Element) -> DataReaderDef:
    qos = None
    for child in reader_elem:
        if _strip_ns(child.tag) == "datareader_qos":
            qos = _parse_endpoint_qos(child)
    return DataReaderDef(
        name=reader_elem.get("name", ""),
        topic_ref=reader_elem.get("topic_ref", ""),
        datareader_qos=qos,
    )


# ── Helpers ─────────────────────────────────────────────────────────────────


def _strip_ns(tag: str) -> str:
    """Remove XML namespace prefix if present."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _get_child_text(elem: ET.Element, child_tag: str) -> str | None:
    """Get text content of a child element."""
    child = elem.find(child_tag)
    if child is not None and child.text:
        return child.text.strip()
    return None


def _elem_to_dict(elem: ET.Element) -> dict:
    """Convert an XML element tree to a nested dict (for raw_extras)."""
    result: dict = dict(elem.attrib)
    for child in elem:
        tag = _strip_ns(child.tag)
        if len(child) > 0:
            result[tag] = _elem_to_dict(child)
        elif child.text and child.text.strip():
            result[tag] = child.text.strip()
    return result