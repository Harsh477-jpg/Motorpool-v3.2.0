from datetime import date, datetime, time

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, String, Text
from sqlalchemy.dialects.mysql import MEDIUMBLOB
from sqlalchemy.orm import Mapped, declared_attr, deferred, mapped_column, relationship

from .db import Base, UTCDateTime, utcnow


class Branch(Base):
    __tablename__ = "branches"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)


class Approvable:
    """A record that counts once someone has compared it with its paper."""

    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    @declared_attr
    def created_by_id(cls) -> Mapped[int | None]:  # who entered it, or last changed what the paper shows
        return mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    @declared_attr
    def approved_by_id(cls) -> Mapped[int | None]:
        return mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    @property
    def approved(self) -> bool:
        return self.approved_at is not None


class User(Base):
    """A user with a branch sees only that branch. Without one, they see the whole fleet."""

    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(190), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20))  # admin | manager | viewer
    active: Mapped[bool] = mapped_column(default=True)
    approved: Mapped[bool] = mapped_column(default=True)  # False for someone who signed up and still waits for an administrator
    # The two sessions that count, one on a computer and one on a phone. A new sign-in replaces the one of its kind,
    # and signing out clears it. Stored as hashes.
    session_id: Mapped[str | None] = mapped_column(String(64))
    session_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    phone_session_id: Mapped[str | None] = mapped_column(String(64))
    phone_session_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    email_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    email_code: Mapped[str | None] = mapped_column(String(64))
    email_code_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    email_code_tries: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id", ondelete="RESTRICT"))
    # Two-step sign-in. The secret is encrypted, and recovery codes are stored as hashes.
    totp_secret: Mapped[str | None] = mapped_column(String(255))
    totp_enabled: Mapped[bool] = mapped_column(default=False)
    totp_last_step: Mapped[int] = mapped_column(BigInteger, default=0)
    recovery_codes: Mapped[list] = mapped_column(JSON, default=list)
    # Which alerts to send, and how
    phone: Mapped[str | None] = mapped_column(String(20))
    notify_level: Mapped[str] = mapped_column(String(10), default="critical")  # critical | warning | info
    notify_email: Mapped[bool] = mapped_column(default=False)
    notify_sms: Mapped[bool] = mapped_column(default=False)
    notify_whatsapp: Mapped[bool] = mapped_column(default=False)

    @property
    def invited(self) -> bool:
        return self.password_hash.startswith("!")

    def end_sessions(self) -> None:
        self.session_id = self.session_until = self.phone_session_id = self.phone_session_until = None


class Driver(Approvable, Base):
    __tablename__ = "drivers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str | None] = mapped_column(String(30))
    license_no: Mapped[str | None] = mapped_column(String(40), unique=True)
    license_expiry: Mapped[date | None]
    active: Mapped[bool] = mapped_column(default=True)
    branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id", ondelete="RESTRICT"))


class Vehicle(Approvable, Base):
    __tablename__ = "vehicles"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    plate: Mapped[str] = mapped_column(String(20), unique=True)
    vin: Mapped[str | None] = mapped_column(String(17), unique=True)
    make: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(50))
    year: Mapped[int]
    fuel_type: Mapped[str] = mapped_column(String(10))  # petrol | diesel | cng | electric
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | workshop | retired
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("drivers.id", ondelete="SET NULL"))
    speed_limit_kmh: Mapped[int] = mapped_column(default=80)
    service_interval_km: Mapped[int] = mapped_column(default=10000)
    last_service_km: Mapped[float] = mapped_column(default=0)
    last_service_date: Mapped[date | None]
    service_base_km: Mapped[float] = mapped_column(default=0)  # where the service counter starts when no service is recorded
    insurance_expiry: Mapped[date | None]
    # Beyond these, an alert is raised. The right values differ between a car and a truck.
    tyre_min_psi: Mapped[float] = mapped_column(default=26)
    energy_min_pct: Mapped[float] = mapped_column(default=15)
    battery_min_v: Mapped[float] = mapped_column(default=11.8)
    coolant_max_c: Mapped[float] = mapped_column(default=112)
    tank_capacity: Mapped[float | None]  # litres, kg or kWh. A bill for more than this is refused
    any_hours: Mapped[bool] = mapped_column(default=False)  # may be driven outside working hours
    device_id: Mapped[str] = mapped_column(String(40), unique=True)
    key_version: Mapped[int] = mapped_column(default=1)
    simulated: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id", ondelete="RESTRICT"))
    tracker_uid: Mapped[str | None] = mapped_column(String(40), unique=True)  # IMEI of a tracker that reports through Traccar
    phone: Mapped[bool] = mapped_column(default=False)  # a driver's phone sent the last reading

    driver: Mapped[Driver | None] = relationship()
    state: Mapped["VehicleState"] = relationship(back_populates="vehicle", cascade="all, delete-orphan")


class VehicleState(Base):
    """The latest known reading for each vehicle. One row per vehicle."""

    __tablename__ = "vehicle_state"
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True)
    last_seen: Mapped[datetime | None] = mapped_column(UTCDateTime)
    lat: Mapped[float | None]
    lng: Mapped[float | None]
    speed_kmh: Mapped[float] = mapped_column(default=0)
    heading: Mapped[float] = mapped_column(default=0)
    ignition: Mapped[bool] = mapped_column(default=False)
    locked: Mapped[bool | None]
    climate_on: Mapped[bool | None]
    climate_temp_c: Mapped[float | None]
    odometer_km: Mapped[float] = mapped_column(default=0)
    tracker_odometer_km: Mapped[float | None]  # as the tracker last sent it, before the correction below
    odometer_offset_km: Mapped[float | None] = mapped_column(default=0)  # added to what the tracker sends; empty: work it out at the next reading
    energy_pct: Mapped[float | None]  # fuel level, or charge for electric vehicles
    battery_v: Mapped[float | None]
    coolant_c: Mapped[float | None]
    tyre_fl_psi: Mapped[float | None]
    tyre_fr_psi: Mapped[float | None]
    tyre_rl_psi: Mapped[float | None]
    tyre_rr_psi: Mapped[float | None]
    fault_code: Mapped[str | None] = mapped_column(String(10))
    # Where impossible readings put the vehicle, and how many came in a row
    doubt_lat: Mapped[float | None]
    doubt_lng: Mapped[float | None]
    doubt_count: Mapped[int] = mapped_column(default=0)

    vehicle: Mapped[Vehicle] = relationship(back_populates="state")


class WorkingHours(Base):
    """When the fleet is normally on the road. There is one row, with id 1. Days count from Monday, which is 0."""

    __tablename__ = "working_hours"
    id: Mapped[int] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=False)
    days: Mapped[list] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4, 5])
    start: Mapped[time] = mapped_column(default=time(8))
    end: Mapped[time] = mapped_column(default=time(20))


class FleetSettings(Base):
    """Choices for the whole fleet. There is one row, with id 1, once someone has made a choice."""

    __tablename__ = "fleet_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    all_features: Mapped[bool] = mapped_column(default=False)
    notice: Mapped[str | None] = mapped_column(Text)  # what drivers accept before their first trip, in the company's own words


class NoticeAccepted(Base):
    """Which driver accepted which notice, and when. Keeps the words, so that a later change does not rewrite history."""

    __tablename__ = "notices_accepted"
    __table_args__ = (Index("ix_notices_driver", "driver_id", "version"), Index("ix_notices_vehicle", "vehicle_id", "version"), Base.__table_args__)
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"))
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("drivers.id", ondelete="SET NULL"))
    vehicle_name: Mapped[str] = mapped_column(String(80))
    driver_name: Mapped[str | None] = mapped_column(String(100))  # None when the vehicle had no driver
    version: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    accepted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Trip(Base):
    __tablename__ = "trips"
    __table_args__ = (Index("ix_trips_vehicle_start", "vehicle_id", "started_at"), Index("ix_trips_start", "started_at"), Base.__table_args__)
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("drivers.id", ondelete="SET NULL"))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    start_lat: Mapped[float]
    start_lng: Mapped[float]
    end_lat: Mapped[float]
    end_lng: Mapped[float]
    distance_km: Mapped[float] = mapped_column(default=0)
    max_speed_kmh: Mapped[float] = mapped_column(default=0)
    idle_seconds: Mapped[float] = mapped_column(default=0)
    harsh_brakes: Mapped[int] = mapped_column(default=0)
    harsh_accels: Mapped[int] = mapped_column(default=0)
    speeding_events: Mapped[int] = mapped_column(default=0)
    energy_used_pct: Mapped[float] = mapped_column(default=0)
    score: Mapped[int | None]

    vehicle: Mapped[Vehicle] = relationship()
    driver: Mapped[Driver | None] = relationship()


class Position(Base):
    """GPS breadcrumbs, recorded only while a trip is running."""

    __tablename__ = "positions"
    __table_args__ = (Index("ix_positions_trip_ts", "trip_id", "ts"), Index("ix_positions_ts", "ts"), Base.__table_args__)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    trip_id: Mapped[int] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"))
    ts: Mapped[datetime] = mapped_column(UTCDateTime)
    lat: Mapped[float]
    lng: Mapped[float]
    speed_kmh: Mapped[float]


class Alert(Base):
    """`resolved_at` is when the condition cleared; `acknowledged_at` is when a person dealt with it.

    An alert is about a vehicle or, for a driving licence, about a driver.
    """

    __tablename__ = "alerts"
    __table_args__ = (
        Index("ix_alerts_vehicle_type", "vehicle_id", "type", "resolved_at"),
        Index("ix_alerts_created", "created_at"),
        Index("ix_alerts_notified", "notified"),
        Base.__table_args__,
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("drivers.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(30))
    severity: Mapped[str] = mapped_column(String(10))  # info | warning | critical
    message: Mapped[str] = mapped_column(String(255))
    lat: Mapped[float | None]
    lng: Mapped[float | None]
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    notified: Mapped[bool] = mapped_column(default=False)  # True once messages about it have been queued

    vehicle: Mapped[Vehicle | None] = relationship()
    driver: Mapped[Driver | None] = relationship()


class Geofence(Base):
    __tablename__ = "geofences"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    lat: Mapped[float]
    lng: Mapped[float]
    radius_m: Mapped[int]
    alert_on: Mapped[str] = mapped_column(String(10), default="both")  # enter | exit | both | none


class GeofencePresence(Base):
    """Which vehicles are inside which zone, so that only crossings raise alerts."""

    __tablename__ = "geofence_presence"
    geofence_id: Mapped[int] = mapped_column(ForeignKey("geofences.id", ondelete="CASCADE"), primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True)


class Command(Base):
    __tablename__ = "commands"
    __table_args__ = (Index("ix_commands_vehicle_status", "vehicle_id", "status"), Base.__table_args__)
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    type: Mapped[str] = mapped_column(String(20))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(10), default="queued")  # queued | sent | succeeded | failed | expired
    detail: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    user: Mapped[User | None] = relationship()


class Maintenance(Base):
    __tablename__ = "maintenance"
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(20))  # service | repair | tyres | inspection | other
    description: Mapped[str] = mapped_column(String(255))
    service_date: Mapped[date]
    odometer_km: Mapped[float]
    cost: Mapped[float | None]
    vendor: Mapped[str | None] = mapped_column(String(100))

    vehicle: Mapped[Vehicle] = relationship()


class Document(Base):
    """A paper that expires, such as a permit. Insurance is kept on the vehicle itself."""

    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(20))  # permit | puc | fitness | registration | road_tax | other
    number: Mapped[str | None] = mapped_column(String(60))
    expires_on: Mapped[date] = mapped_column(index=True)
    notes: Mapped[str | None] = mapped_column(String(255))

    vehicle: Mapped[Vehicle] = relationship()


class FuelBill(Approvable, Base):
    __tablename__ = "fuel_bills"
    __table_args__ = (Index("ix_fuel_vehicle_odometer", "vehicle_id", "odometer_km"), Index("ix_fuel_date", "filled_on"), Base.__table_args__)
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    filled_on: Mapped[date]
    quantity: Mapped[float]  # litres, kg for CNG, kWh for electric
    amount: Mapped[float]
    odometer_km: Mapped[float]
    full_tank: Mapped[bool] = mapped_column(default=True)
    station: Mapped[str | None] = mapped_column(String(100))
    bill_no: Mapped[str | None] = mapped_column(String(60))

    vehicle: Mapped[Vehicle] = relationship()


class Proof(Base):
    """A photo or PDF of the paper behind a record. No file can stand for two records."""

    __tablename__ = "proofs"
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("drivers.id", ondelete="CASCADE"))
    fuel_bill_id: Mapped[int | None] = mapped_column(ForeignKey("fuel_bills.id", ondelete="CASCADE"))
    mime: Mapped[str] = mapped_column(String(40))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    data: Mapped[bytes] = deferred(mapped_column(MEDIUMBLOB, nullable=False))
    uploaded_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class Notification(Base):
    """Messages waiting to go out, and what became of them."""

    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_due", "status", "next_attempt_at"), Base.__table_args__)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(String(10))  # push | email | sms | whatsapp
    recipient: Mapped[str] = mapped_column(String(190))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    secret: Mapped[bool] = mapped_column(default=False)  # the text holds a sign-in link, so it is erased once handled
    status: Mapped[str] = mapped_column(String(10), default="queued")  # queued | sent | failed
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    error: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class PushDevice(Base):
    """A browser that agreed to show notifications for someone."""

    __tablename__ = "push_devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    endpoint: Mapped[str] = mapped_column(Text)
    endpoint_hash: Mapped[str] = mapped_column(String(64), unique=True)  # MySQL cannot make long text unique
    p256dh: Mapped[str] = mapped_column(String(120))
    auth: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AuditEvent(Base):
    """Who did what. Names are copied, so the log still makes sense after a record or an account is gone."""

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_at", "at"), Base.__table_args__)
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    user_name: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(30), default="")
    name: Mapped[str] = mapped_column(String(190), default="")
    detail: Mapped[str] = mapped_column(String(500), default="")


class UnlinkedTracker(Base):
    """Trackers that report through Traccar but do not belong to a vehicle yet."""

    __tablename__ = "unlinked_trackers"
    uid: Mapped[str] = mapped_column(String(40), primary_key=True)
    protocol: Mapped[str | None] = mapped_column(String(30))
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime)
    lat: Mapped[float]
    lng: Mapped[float]
