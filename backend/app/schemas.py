from datetime import date, datetime, time, timezone
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from . import genuine

Text = lambda n: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=n)]  # noqa: E731
OptText = lambda n: Annotated[str, StringConstraints(strip_whitespace=True, max_length=n), AfterValidator(lambda v: v or None)] | None  # noqa: E731
Lat = Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
Lng = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, max_length=190), AfterValidator(genuine.email_address)]
Password = Annotated[str, Field(max_length=200), AfterValidator(genuine.strong_password)]
Phone = Annotated[str | None, Field(max_length=30), AfterValidator(genuine.phone_number)]
Role = Literal["admin", "manager", "viewer"]
CommandType = Literal["lock", "unlock", "engine_start", "engine_stop", "climate_on", "climate_off", "horn_lights"]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginIn(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=190)]
    password: str = Field(max_length=200)
    code: str | None = Field(None, max_length=20)  # second step


class UserOut(Out):
    id: int
    name: str
    email: str
    role: Role
    active: bool
    branch_id: int | None
    two_step: bool = Field(validation_alias="totp_enabled")
    invited: bool  # has not chosen a password yet
    approved: bool
    email_verified_at: datetime | None


class TwoStepNeeded(BaseModel):
    two_step_needed: Literal[True] = True


class Waiting(BaseModel):
    """The password is right, but the account cannot be used yet."""

    waiting_for: Literal["email", "approval"]


class SignupIn(BaseModel):
    name: Text(100)
    email: Email
    password: Password

    @model_validator(mode="after")
    def _not_about_me(self):
        genuine.not_about(self.password, self.name, self.email)
        return self


class ConfirmEmailIn(LoginIn):
    code: str = Field(max_length=20)


class FirstAdminIn(SignupIn):
    setup_code: str = Field(max_length=40)


class ApproveUserIn(BaseModel):
    role: Role
    branch_id: int | None = None


class ApproveIn(BaseModel):
    seen: str = Field(max_length=64)  # stands for what the approver had on the screen


class UserIn(BaseModel):
    name: Text(100)
    email: Email
    role: Role
    password: Password | None = None  # without one, the person chooses it through a link
    branch_id: int | None = None


class UserImport(BaseModel):
    name: Text(100)
    email: Email
    role: Role
    branch_id: int | None = None
    phone: Phone = None


class UserPatch(BaseModel):
    role: Role | None = None
    active: bool | None = None
    password: Password | None = None
    branch_id: int | None = None  # left alone when absent, cleared when null
    reset_two_step: bool = False


class ForgotIn(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=190)]


class ResetIn(BaseModel):
    token: str = Field(max_length=1000)
    new: Password


class ConfirmIn(BaseModel):
    password: str = Field(max_length=200)


class CodeIn(BaseModel):
    code: str = Field(max_length=20)


class DisableTwoStepIn(ConfirmIn, CodeIn):
    pass


class NotifyIn(BaseModel):
    phone: Phone = None
    level: Literal["critical", "warning", "info"]
    email: bool
    sms: bool
    whatsapp: bool


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=80, max_length=120)
    auth: str = Field(min_length=16, max_length=60)


class PushIn(BaseModel):
    endpoint: str = Field(max_length=2000)
    keys: PushKeys


class PushOut(BaseModel):
    endpoint: str = Field(max_length=2000)


class BranchIn(BaseModel):
    name: Text(80)


class BranchOut(Out):
    id: int
    name: str


class PasswordIn(BaseModel):
    current: str = Field(max_length=200)
    new: Password


class DriverIn(BaseModel):
    name: Text(100)
    phone: Phone = None
    license_no: Annotated[str | None, Field(max_length=40), AfterValidator(genuine.licence_number)] = None
    license_expiry: date | None = None
    active: bool = True
    branch_id: int | None = None


class DriverOut(Out):
    id: int
    name: str
    phone: str | None
    license_no: str | None
    license_expiry: date | None
    active: bool
    branch_id: int | None
    approved: bool


class NoticeIn(BaseModel):
    version: str = Field(max_length=16)


class FleetIn(BaseModel):
    all_features: bool | None = None
    notice: str | None = Field(None, max_length=4000)  # empty goes back to the standard words


class DriverStats(DriverOut):
    notice_accepted_at: datetime | None
    vehicle: str | None
    trips: int
    distance_km: float
    score: int | None
    speeding_events: int
    harsh_events: int


def _not_later(year: int) -> int:
    if year > date.today().year + 1:
        raise ValueError("this year is still to come")
    return year


class VehicleIn(BaseModel):
    name: Text(80)
    plate: Annotated[str, StringConstraints(min_length=2, max_length=30), AfterValidator(genuine.plate_number)]
    vin: Annotated[str | None, Field(max_length=30), AfterValidator(genuine.chassis_number)] = None
    make: Text(50)
    model: Text(50)
    year: Annotated[int, Field(ge=1950), AfterValidator(_not_later)]
    fuel_type: Literal["petrol", "diesel", "cng", "electric"]
    status: Literal["active", "workshop", "retired"] = "active"
    driver_id: int | None = None
    speed_limit_kmh: int = Field(80, ge=10, le=200)
    service_interval_km: int = Field(10000, ge=500, le=100000)
    insurance_expiry: date | None = None
    tyre_min_psi: float = Field(26, ge=5, le=180, allow_inf_nan=False)
    energy_min_pct: float = Field(15, ge=0, le=90, allow_inf_nan=False)
    battery_min_v: float = Field(11.8, ge=5, le=30, allow_inf_nan=False)
    coolant_max_c: float = Field(112, ge=60, le=180, allow_inf_nan=False)
    any_hours: bool = False
    tank_capacity: float | None = Field(None, gt=0, le=2000, allow_inf_nan=False)
    branch_id: int | None = None
    tracker_uid: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40, pattern=r"^[A-Za-z0-9_-]*$"), AfterValidator(lambda v: v or None)] | None = None


class VehicleCreate(VehicleIn):
    simulated: bool = False
    odometer_km: float = Field(0, ge=0, le=3_000_000)


class OdometerIn(BaseModel):
    odometer_km: float = Field(ge=0, le=3_000_000, allow_inf_nan=False)
    last_service_km: float | None = Field(None, ge=0, le=3_000_000, allow_inf_nan=False)  # left alone when absent


class WorkingHours(Out):
    enabled: bool
    days: Annotated[list[Annotated[int, Field(ge=0, le=6)]], AfterValidator(lambda v: sorted(set(v)))]  # Monday is 0
    start: time
    end: time


class StateOut(Out):
    last_seen: datetime | None
    lat: float | None
    lng: float | None
    speed_kmh: float
    heading: float
    ignition: bool
    locked: bool | None
    climate_on: bool | None
    climate_temp_c: float | None
    odometer_km: float
    energy_pct: float | None
    battery_v: float | None
    coolant_c: float | None
    tyre_fl_psi: float | None
    tyre_fr_psi: float | None
    tyre_rl_psi: float | None
    tyre_rr_psi: float | None
    fault_code: str | None


class VehicleOut(Out):
    id: int
    name: str
    plate: str
    vin: str | None
    make: str
    model: str
    year: int
    fuel_type: str
    status: str
    driver_id: int | None
    driver: DriverOut | None
    speed_limit_kmh: int
    service_interval_km: int
    last_service_km: float
    last_service_date: date | None
    insurance_expiry: date | None
    tyre_min_psi: float
    energy_min_pct: float
    battery_min_v: float
    coolant_max_c: float
    any_hours: bool
    tank_capacity: float | None
    approved: bool
    simulated: bool
    branch_id: int | None
    tracker_uid: str | None
    phone: bool
    commands: list[str]
    state: StateOut
    activity: Literal["moving", "idling", "parked", "offline"]
    service_due_in_km: float


class TripOut(Out):
    id: int
    vehicle_id: int
    vehicle_name: str
    plate: str
    driver_name: str | None
    started_at: datetime
    ended_at: datetime | None
    start_lat: float
    start_lng: float
    end_lat: float
    end_lng: float
    distance_km: float
    max_speed_kmh: float
    idle_seconds: float
    harsh_brakes: int
    harsh_accels: int
    speeding_events: int
    energy_used_pct: float
    score: int | None


class PointOut(Out):
    ts: datetime
    lat: float
    lng: float
    speed_kmh: float


class TripDetail(TripOut):
    points: list[PointOut]


class AlertOut(Out):
    id: int
    vehicle_id: int | None
    vehicle_name: str | None
    plate: str | None
    driver_name: str | None
    type: str
    severity: str
    message: str
    lat: float | None
    lng: float | None
    created_at: datetime
    resolved_at: datetime | None
    acknowledged_at: datetime | None


class GeofenceIn(BaseModel):
    name: Text(80)
    lat: Lat
    lng: Lng
    radius_m: int = Field(ge=50, le=50_000)
    alert_on: Literal["enter", "exit", "both", "none"] = "both"


class GeofenceOut(Out):
    id: int
    name: str
    lat: float
    lng: float
    radius_m: int
    alert_on: str
    vehicles_inside: int = 0


class CommandIn(BaseModel):
    type: CommandType
    temp_c: float | None = Field(None, ge=16, le=30)


class CommandOut(Out):
    id: int
    type: str
    params: dict
    status: str
    detail: str | None
    user_name: str | None
    created_at: datetime
    completed_at: datetime | None


class MaintenanceIn(BaseModel):
    vehicle_id: int
    type: Literal["service", "repair", "tyres", "inspection", "other"]
    description: Text(255)
    service_date: date
    odometer_km: float = Field(ge=0, le=3_000_000, allow_inf_nan=False)
    cost: float | None = Field(None, ge=0, le=1e9, allow_inf_nan=False)
    vendor: OptText(100) = None


class MaintenanceOut(Out):
    id: int
    vehicle_id: int
    vehicle_name: str
    plate: str
    type: str
    description: str
    service_date: date
    odometer_km: float
    cost: float | None
    vendor: str | None


class DocumentIn(BaseModel):
    vehicle_id: int
    type: Literal["permit", "puc", "fitness", "registration", "road_tax", "other"]
    number: OptText(60) = None
    expires_on: date
    notes: OptText(255) = None


class DocumentOut(Out):
    id: int
    vehicle_id: int
    vehicle_name: str
    plate: str
    type: str
    number: str | None
    expires_on: date
    notes: str | None


class FuelIn(BaseModel):
    vehicle_id: int
    filled_on: date
    quantity: float = Field(gt=0, le=2000, allow_inf_nan=False)
    amount: float = Field(gt=0, le=1e7, allow_inf_nan=False)
    odometer_km: float = Field(ge=0, le=3_000_000, allow_inf_nan=False)
    full_tank: bool = True
    station: Text(100)
    bill_no: Text(60)


class FuelOut(Out):
    id: int
    vehicle_id: int
    vehicle_name: str
    plate: str
    unit: str
    filled_on: date
    quantity: float
    amount: float
    odometer_km: float
    full_tank: bool
    station: str | None
    bill_no: str | None
    approved: bool
    km_per_unit: float | None  # since the previous full tank


class ImportOut(BaseModel):
    rows: int
    saved: int
    problems: list[dict]


def _utc(v: datetime) -> datetime:
    return v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v.astimezone(timezone.utc)


Psi = Annotated[float, Field(ge=0, le=200, allow_inf_nan=False)]


class TelemetryIn(BaseModel):
    """What a tracker sends. Only position, speed and ignition are required."""

    ts: Annotated[datetime, AfterValidator(_utc)] | None = None
    lat: Lat
    lng: Lng
    speed_kmh: float = Field(ge=0, le=400, allow_inf_nan=False)
    ignition: bool
    mock: bool = Field(False, description="True when another app gives the phone a false location")
    heading: float | None = Field(None, ge=0, le=360, allow_inf_nan=False)
    locked: bool | None = None
    climate_on: bool | None = None
    climate_temp_c: float | None = Field(None, ge=-50, le=80, allow_inf_nan=False)
    odometer_km: float | None = Field(None, ge=0, le=3_000_000, allow_inf_nan=False)
    energy_pct: float | None = Field(None, ge=0, le=100, allow_inf_nan=False)
    battery_v: float | None = Field(None, ge=0, le=1000, allow_inf_nan=False)
    coolant_c: float | None = Field(None, ge=-60, le=250, allow_inf_nan=False)
    tyre_fl_psi: Psi | None = None
    tyre_fr_psi: Psi | None = None
    tyre_rl_psi: Psi | None = None
    tyre_rr_psi: Psi | None = None
    fault_code: Annotated[str, StringConstraints(max_length=10)] | None = None


class DeviceCommand(Out):
    id: int
    type: str
    params: dict


class TelemetryReply(BaseModel):
    accepted: bool
    commands: list[DeviceCommand]


class CommandResult(BaseModel):
    ok: bool
    detail: Annotated[str, StringConstraints(max_length=255)] | None = None


class TraccarPosition(BaseModel):
    protocol: str | None = None
    valid: bool = True  # False: the tracker has no satellites now and repeats an old place
    deviceTime: datetime | None = None
    fixTime: datetime | None = None
    latitude: Lat
    longitude: Lng
    speed: float = Field(0, ge=0, allow_inf_nan=False)  # knots
    course: float | None = None
    attributes: dict = {}


class TraccarDevice(BaseModel):
    uniqueId: str = Field(min_length=1, max_length=40)


class TraccarIn(BaseModel):
    """What Traccar sends with forward.type set to json. Fields that are not used here are ignored."""

    position: TraccarPosition
    device: TraccarDevice
