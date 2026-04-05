"""Validate a parsed DDS profile for correctness and detect potential issues."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from simulata.config import DurabilityKind, OwnershipKind, ReliabilityKind
from simulata.dds_profile.mapper import endpoint_qos_to_profile
from simulata.dds_profile.models import DdsProfile


class IssueSeverity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass
class ValidationIssue:
    severity: IssueSeverity
    message: str
    location: str = ""  # e.g. "SensorNode/ReadingWriter"


@dataclass
class ValidationResult:
    valid: bool = True
    issues: list[ValidationIssue] = field(default_factory=list)

    def add(self, severity: IssueSeverity, message: str, location: str = "") -> None:
        self.issues.append(ValidationIssue(severity=severity, message=message, location=location))
        if severity == IssueSeverity.ERROR:
            self.valid = False

    @property
    def errors(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == IssueSeverity.ERROR]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == IssueSeverity.WARNING]


def validate_profile(profile: DdsProfile) -> ValidationResult:
    """Validate a DdsProfile for structural correctness and potential issues."""
    result = ValidationResult()

    _check_empty_profile(profile, result)
    _check_dangling_domain_refs(profile, result)
    _check_dangling_topic_refs(profile, result)
    _check_dangling_qos_refs(profile, result)
    _check_dangling_type_refs(profile, result)
    _check_topic_type_refs(profile, result)
    _check_qos_compatibility(profile, result)

    return result


def _check_empty_profile(profile: DdsProfile, result: ValidationResult) -> None:
    if not profile.all_participants:
        result.add(IssueSeverity.WARNING, "No participants defined in profile")
    if not profile.all_topics:
        result.add(IssueSeverity.WARNING, "No topics defined in profile")
    if not profile.type_definitions:
        result.add(IssueSeverity.INFO, "No type definitions found in profile")


def _check_dangling_domain_refs(profile: DdsProfile, result: ValidationResult) -> None:
    for p in profile.all_participants:
        if p.domain_ref:
            domain = profile.resolve_domain(p.domain_ref)
            if domain is None:
                result.add(
                    IssueSeverity.ERROR,
                    f"Domain reference '{p.domain_ref}' not found",
                    location=p.name,
                )


def _check_dangling_topic_refs(profile: DdsProfile, result: ValidationResult) -> None:
    all_topic_names = {t.name for t in profile.all_topics}

    for participant_name, writer in profile.all_writers:
        if writer.topic_ref not in all_topic_names:
            result.add(
                IssueSeverity.ERROR,
                f"Writer topic_ref '{writer.topic_ref}' not found in any domain",
                location=f"{participant_name}/{writer.name}",
            )

    for participant_name, reader in profile.all_readers:
        if reader.topic_ref not in all_topic_names:
            result.add(
                IssueSeverity.ERROR,
                f"Reader topic_ref '{reader.topic_ref}' not found in any domain",
                location=f"{participant_name}/{reader.name}",
            )


def _check_dangling_qos_refs(profile: DdsProfile, result: ValidationResult) -> None:
    for participant_name, writer in profile.all_writers:
        if writer.datawriter_qos and writer.datawriter_qos.base_name:
            ref = writer.datawriter_qos.base_name
            if profile.resolve_qos(ref) is None:
                result.add(
                    IssueSeverity.ERROR,
                    f"QoS reference '{ref}' not found",
                    location=f"{participant_name}/{writer.name}",
                )

    for participant_name, reader in profile.all_readers:
        if reader.datareader_qos and reader.datareader_qos.base_name:
            ref = reader.datareader_qos.base_name
            if profile.resolve_qos(ref) is None:
                result.add(
                    IssueSeverity.ERROR,
                    f"QoS reference '{ref}' not found",
                    location=f"{participant_name}/{reader.name}",
                )


def _check_dangling_type_refs(profile: DdsProfile, result: ValidationResult) -> None:
    type_names = {t.name for t in profile.type_definitions}

    for domain in profile.all_domains:
        for rt in domain.registered_types:
            if rt.type_ref and rt.type_ref not in type_names:
                result.add(
                    IssueSeverity.ERROR,
                    f"Type reference '{rt.type_ref}' not found in type definitions",
                    location=f"{domain.name}/{rt.name}",
                )


def _check_topic_type_refs(profile: DdsProfile, result: ValidationResult) -> None:
    """Check that each topic's register_type_ref resolves to a registered type in its domain."""
    for domain in profile.all_domains:
        registered_type_names = {rt.name for rt in domain.registered_types}
        for topic in domain.topics:
            if topic.register_type_ref and topic.register_type_ref not in registered_type_names:
                result.add(
                    IssueSeverity.ERROR,
                    f"Topic '{topic.name}' references unregistered type "
                    f"'{topic.register_type_ref}' — not in domain '{domain.name}' registered types",
                    location=f"{domain.name}/{topic.name}",
                )


def _check_qos_compatibility(profile: DdsProfile, result: ValidationResult) -> None:
    """Detect writer/reader pairs on the same topic with incompatible QoS."""
    # Group writers and readers by topic
    writers_by_topic: dict[str, list[tuple[str, str]]] = {}  # topic -> [(participant, writer_name)]
    readers_by_topic: dict[str, list[tuple[str, str]]] = {}

    for participant_name, writer in profile.all_writers:
        topic = writer.topic_ref
        writers_by_topic.setdefault(topic, []).append((participant_name, writer.name))

    for participant_name, reader in profile.all_readers:
        topic = reader.topic_ref
        readers_by_topic.setdefault(topic, []).append((participant_name, reader.name))

    # Check each writer/reader pair on same topic
    for topic in writers_by_topic:
        if topic not in readers_by_topic:
            continue

        for w_participant, w_name in writers_by_topic[topic]:
            w_qos = endpoint_qos_to_profile(
                _find_writer_qos(profile, w_participant, w_name),
                profile,
            )
            for r_participant, r_name in readers_by_topic[topic]:
                r_qos = endpoint_qos_to_profile(
                    _find_reader_qos(profile, r_participant, r_name),
                    profile,
                )

                # Reliability check: BE writer + RELIABLE reader = incompatible
                if (
                    w_qos.reliability == ReliabilityKind.BEST_EFFORT
                    and r_qos.reliability == ReliabilityKind.RELIABLE
                ):
                    result.add(
                        IssueSeverity.WARNING,
                        f"Incompatible reliability on topic '{topic}': "
                        f"writer '{w_participant}/{w_name}' offers BEST_EFFORT "
                        f"but reader '{r_participant}/{r_name}' requests RELIABLE",
                        location=f"{topic}",
                    )

                # Durability check: writer durability < reader durability = incompatible
                dur_order = [
                    DurabilityKind.VOLATILE,
                    DurabilityKind.TRANSIENT_LOCAL,
                    DurabilityKind.TRANSIENT,
                    DurabilityKind.PERSISTENT,
                ]
                w_dur_idx = dur_order.index(w_qos.durability)
                r_dur_idx = dur_order.index(r_qos.durability)
                if w_dur_idx < r_dur_idx:
                    result.add(
                        IssueSeverity.WARNING,
                        f"Incompatible durability on topic '{topic}': "
                        f"writer '{w_participant}/{w_name}' offers {w_qos.durability.value} "
                        f"but reader '{r_participant}/{r_name}' requests {r_qos.durability.value}",
                        location=f"{topic}",
                    )

                # Deadline check: writer must commit to publishing at least as often as reader requires.
                # writer.deadline_ms <= reader.deadline_ms (smaller period = more frequent).
                if r_qos.deadline_ms is not None:
                    if w_qos.deadline_ms is None or w_qos.deadline_ms > r_qos.deadline_ms:
                        result.add(
                            IssueSeverity.WARNING,
                            f"Incompatible deadline on topic '{topic}': "
                            f"writer '{w_participant}/{w_name}' offers deadline="
                            f"{'none' if w_qos.deadline_ms is None else f'{w_qos.deadline_ms}ms'} "
                            f"but reader '{r_participant}/{r_name}' requests {r_qos.deadline_ms}ms",
                            location=f"{topic}",
                        )

                # Ownership: kind must match exactly (SHARED vs EXCLUSIVE)
                if w_qos.ownership != r_qos.ownership:
                    result.add(
                        IssueSeverity.WARNING,
                        f"Incompatible ownership on topic '{topic}': "
                        f"writer '{w_participant}/{w_name}' offers {w_qos.ownership.value} "
                        f"but reader '{r_participant}/{r_name}' requests {r_qos.ownership.value}",
                        location=f"{topic}",
                    )

    # Warn about topics with writers but no readers
    for topic in writers_by_topic:
        if topic not in readers_by_topic:
            result.add(
                IssueSeverity.INFO,
                f"Topic '{topic}' has writers but no readers",
            )

    # Warn about topics with readers but no writers
    for topic in readers_by_topic:
        if topic not in writers_by_topic:
            result.add(
                IssueSeverity.INFO,
                f"Topic '{topic}' has readers but no writers",
            )


def _find_writer_qos(profile: DdsProfile, participant_name: str, writer_name: str):
    for p in profile.all_participants:
        if p.name == participant_name:
            for pub in p.publishers:
                for w in pub.data_writers:
                    if w.name == writer_name:
                        return w.datawriter_qos
    return None


def _find_reader_qos(profile: DdsProfile, participant_name: str, reader_name: str):
    for p in profile.all_participants:
        if p.name == participant_name:
            for sub in p.subscribers:
                for r in sub.data_readers:
                    if r.name == reader_name:
                        return r.datareader_qos
    return None