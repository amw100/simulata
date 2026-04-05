"""Pydantic models representing a parsed RTI Connext DDS XML profile."""

from __future__ import annotations

from pydantic import BaseModel, Field


# ── Type definitions ────────────────────────────────────────────────────────


class TypeMember(BaseModel):
    """A field/member within a DDS type definition."""

    name: str
    type: str  # e.g. "long", "double", "string", "float", "unsignedLongLong"
    string_max_length: int | None = None
    key: bool = False


class TypeDef(BaseModel):
    """A DDS type definition (struct, union, enum)."""

    name: str
    kind: str = "struct"  # "struct", "union", "enum"
    members: list[TypeMember] = Field(default_factory=list)


# ── QoS definitions ────────────────────────────────────────────────────────


class EndpointQos(BaseModel):
    """QoS policies for a datawriter or datareader."""

    reliability_kind: str | None = None  # "RELIABLE_RELIABILITY_QOS" etc.
    durability_kind: str | None = None
    history_kind: str | None = None
    history_depth: int | None = None
    deadline_period_sec: float | None = None
    deadline_period_nanosec: int | None = None
    lifespan_duration_sec: float | None = None
    lifespan_duration_nanosec: int | None = None
    ownership_kind: str | None = None
    ownership_strength: int | None = None
    liveliness_kind: str | None = None
    liveliness_lease_sec: float | None = None
    liveliness_lease_nanosec: int | None = None
    destination_order_kind: str | None = None
    base_name: str | None = None  # e.g. "SensorQosLib::ReliableSensor"
    raw_extras: dict = Field(default_factory=dict)


class QosProfileDef(BaseModel):
    """A named QoS profile containing writer and reader QoS."""

    name: str
    is_default_qos: bool = False
    base_name: str | None = None  # inheritance from another profile
    datawriter_qos: EndpointQos | None = None
    datareader_qos: EndpointQos | None = None
    topic_qos: EndpointQos | None = None
    participant_qos: dict = Field(default_factory=dict)  # raw for now


class QosLibrary(BaseModel):
    """A library of named QoS profiles."""

    name: str
    profiles: list[QosProfileDef] = Field(default_factory=list)


# ── Domain definitions ──────────────────────────────────────────────────────


class RegisteredType(BaseModel):
    """A type registered within a domain."""

    name: str
    type_ref: str  # references a TypeDef.name


class TopicDef(BaseModel):
    """A topic defined within a domain."""

    name: str
    register_type_ref: str  # references RegisteredType.name
    topic_qos_base_name: str | None = None  # e.g. "SensorQosLib::ReliableSensor"


class DomainDef(BaseModel):
    """A DDS domain definition."""

    name: str
    domain_id: int = 0
    registered_types: list[RegisteredType] = Field(default_factory=list)
    topics: list[TopicDef] = Field(default_factory=list)


# ── Participant definitions ─────────────────────────────────────────────────


class DataWriterDef(BaseModel):
    """A data writer endpoint definition."""

    name: str
    topic_ref: str  # references TopicDef.name
    datawriter_qos: EndpointQos | None = None


class DataReaderDef(BaseModel):
    """A data reader endpoint definition."""

    name: str
    topic_ref: str  # references TopicDef.name
    datareader_qos: EndpointQos | None = None


class PublisherDef(BaseModel):
    """A publisher containing data writers."""

    name: str
    data_writers: list[DataWriterDef] = Field(default_factory=list)


class SubscriberDef(BaseModel):
    """A subscriber containing data readers."""

    name: str
    data_readers: list[DataReaderDef] = Field(default_factory=list)


class ParticipantDef(BaseModel):
    """A DDS domain participant definition."""

    name: str
    domain_ref: str  # e.g. "SensorDomains::SensorDomain"
    participant_qos_ref: str | None = None
    publishers: list[PublisherDef] = Field(default_factory=list)
    subscribers: list[SubscriberDef] = Field(default_factory=list)


class DomainParticipantLibrary(BaseModel):
    """A library of participant definitions."""

    name: str
    participants: list[ParticipantDef] = Field(default_factory=list)


class DomainLibrary(BaseModel):
    """A library of domain definitions."""

    name: str
    domains: list[DomainDef] = Field(default_factory=list)


# ── Top-level profile ──────────────────────────────────────────────────────


class DdsProfile(BaseModel):
    """Complete parsed DDS profile from an RTI XML file."""

    name: str = ""
    source_file: str = ""
    source_xml: str = ""  # preserved raw XML
    qos_libraries: list[QosLibrary] = Field(default_factory=list)
    type_definitions: list[TypeDef] = Field(default_factory=list)
    domain_libraries: list[DomainLibrary] = Field(default_factory=list)
    participant_libraries: list[DomainParticipantLibrary] = Field(default_factory=list)

    # ── Convenience accessors ───────────────────────────────────────────

    @property
    def all_domains(self) -> list[DomainDef]:
        return [d for lib in self.domain_libraries for d in lib.domains]

    @property
    def all_participants(self) -> list[ParticipantDef]:
        return [p for lib in self.participant_libraries for p in lib.participants]

    @property
    def all_topics(self) -> list[TopicDef]:
        return [t for d in self.all_domains for t in d.topics]

    @property
    def all_writers(self) -> list[tuple[str, DataWriterDef]]:
        """Returns (participant_name, writer) pairs."""
        result = []
        for p in self.all_participants:
            for pub in p.publishers:
                for w in pub.data_writers:
                    result.append((p.name, w))
        return result

    @property
    def all_readers(self) -> list[tuple[str, DataReaderDef]]:
        """Returns (participant_name, reader) pairs."""
        result = []
        for p in self.all_participants:
            for sub in p.subscribers:
                for r in sub.data_readers:
                    result.append((p.name, r))
        return result

    def resolve_domain(self, domain_ref: str) -> DomainDef | None:
        """Resolve a domain reference like 'SensorDomains::SensorDomain'."""
        parts = domain_ref.split("::")
        if len(parts) == 2:
            lib_name, domain_name = parts
            for lib in self.domain_libraries:
                if lib.name == lib_name:
                    for d in lib.domains:
                        if d.name == domain_name:
                            return d
        # Fallback: search by domain name only
        for d in self.all_domains:
            if d.name == domain_ref:
                return d
        return None

    def resolve_qos(self, qos_ref: str) -> QosProfileDef | None:
        """Resolve a QoS reference like 'SensorQosLib::ReliableSensor'."""
        parts = qos_ref.split("::")
        if len(parts) == 2:
            lib_name, profile_name = parts
            for lib in self.qos_libraries:
                if lib.name == lib_name:
                    for p in lib.profiles:
                        if p.name == profile_name:
                            return p
        return None

    def resolve_type(self, type_name: str) -> TypeDef | None:
        """Resolve a type definition by name."""
        for t in self.type_definitions:
            if t.name == type_name:
                return t
        return None