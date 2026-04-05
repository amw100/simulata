"""Map RTI DDS XML QoS definitions to internal Simulata QosProfile."""

from __future__ import annotations

from simulata.config import (
    DurabilityKind,
    HistoryKind,
    OwnershipKind,
    QosProfile,
    ReliabilityKind,
)
from simulata.dds_profile.models import DdsProfile, EndpointQos

# RTI XML QoS kind → Simulata enum mappings
_RELIABILITY_MAP: dict[str, ReliabilityKind] = {
    "RELIABLE_RELIABILITY_QOS": ReliabilityKind.RELIABLE,
    "BEST_EFFORT_RELIABILITY_QOS": ReliabilityKind.BEST_EFFORT,
}

_DURABILITY_MAP: dict[str, DurabilityKind] = {
    "VOLATILE_DURABILITY_QOS": DurabilityKind.VOLATILE,
    "TRANSIENT_LOCAL_DURABILITY_QOS": DurabilityKind.TRANSIENT_LOCAL,
    "TRANSIENT_DURABILITY_QOS": DurabilityKind.TRANSIENT,
    "PERSISTENT_DURABILITY_QOS": DurabilityKind.PERSISTENT,
}

_HISTORY_MAP: dict[str, HistoryKind] = {
    "KEEP_LAST_HISTORY_QOS": HistoryKind.KEEP_LAST,
    "KEEP_ALL_HISTORY_QOS": HistoryKind.KEEP_ALL,
}

_OWNERSHIP_MAP: dict[str, OwnershipKind] = {
    "SHARED_OWNERSHIP_QOS": OwnershipKind.SHARED,
    "EXCLUSIVE_OWNERSHIP_QOS": OwnershipKind.EXCLUSIVE,
}


def endpoint_qos_to_profile(
    qos: EndpointQos | None,
    profile: DdsProfile | None = None,
    name: str = "default",
) -> QosProfile:
    """Convert an RTI EndpointQos to a Simulata QosProfile.

    If the EndpointQos has a base_name reference and a DdsProfile is provided,
    the base profile's QoS is resolved first, then overridden by explicit values.
    """
    result = QosProfile(name=name)

    # Resolve base profile if referenced
    if qos and qos.base_name and profile:
        base_profile = profile.resolve_qos(qos.base_name)
        if base_profile:
            base_qos = base_profile.datawriter_qos or base_profile.datareader_qos
            if base_qos:
                result = _apply_endpoint_qos(result, base_qos)

    # Apply explicit values (override base)
    if qos:
        result = _apply_endpoint_qos(result, qos)

    result.name = name
    return result


def _apply_endpoint_qos(target: QosProfile, qos: EndpointQos) -> QosProfile:
    """Apply EndpointQos values onto a QosProfile."""
    if qos.reliability_kind and qos.reliability_kind in _RELIABILITY_MAP:
        target.reliability = _RELIABILITY_MAP[qos.reliability_kind]

    if qos.durability_kind and qos.durability_kind in _DURABILITY_MAP:
        target.durability = _DURABILITY_MAP[qos.durability_kind]

    if qos.history_kind and qos.history_kind in _HISTORY_MAP:
        target.history_kind = _HISTORY_MAP[qos.history_kind]

    if qos.history_depth is not None:
        target.history_depth = qos.history_depth

    if qos.ownership_kind and qos.ownership_kind in _OWNERSHIP_MAP:
        target.ownership = _OWNERSHIP_MAP[qos.ownership_kind]

    if qos.ownership_strength is not None:
        target.ownership_strength = qos.ownership_strength

    if qos.deadline_period_sec is not None:
        target.deadline_ms = int(qos.deadline_period_sec * 1000)
        if qos.deadline_period_nanosec:
            target.deadline_ms += qos.deadline_period_nanosec // 1_000_000

    if qos.lifespan_duration_sec is not None:
        target.lifespan_ms = int(qos.lifespan_duration_sec * 1000)
        if qos.lifespan_duration_nanosec:
            target.lifespan_ms += qos.lifespan_duration_nanosec // 1_000_000

    return target


def resolve_writer_qos(
    profile: DdsProfile,
    participant_name: str,
    writer_name: str,
) -> QosProfile:
    """Resolve the effective QoS for a specific writer in the profile."""
    for p in profile.all_participants:
        if p.name == participant_name:
            for pub in p.publishers:
                for w in pub.data_writers:
                    if w.name == writer_name:
                        return endpoint_qos_to_profile(
                            w.datawriter_qos,
                            profile,
                            name=f"{participant_name}/{writer_name}",
                        )
    return QosProfile(name=f"{participant_name}/{writer_name}")


def resolve_reader_qos(
    profile: DdsProfile,
    participant_name: str,
    reader_name: str,
) -> QosProfile:
    """Resolve the effective QoS for a specific reader in the profile."""
    for p in profile.all_participants:
        if p.name == participant_name:
            for sub in p.subscribers:
                for r in sub.data_readers:
                    if r.name == reader_name:
                        return endpoint_qos_to_profile(
                            r.datareader_qos,
                            profile,
                            name=f"{participant_name}/{reader_name}",
                        )
    return QosProfile(name=f"{participant_name}/{reader_name}")