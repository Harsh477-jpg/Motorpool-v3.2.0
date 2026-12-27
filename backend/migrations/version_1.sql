-- The tables of version 1. The first migration runs this.

CREATE TABLE drivers (
	id INTEGER NOT NULL AUTO_INCREMENT,
	name VARCHAR(100) NOT NULL,
	phone VARCHAR(30),
	license_no VARCHAR(40),
	license_expiry DATE,
	active BOOL NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (license_no)
)ENGINE=InnoDB CHARSET=utf8mb4;


CREATE TABLE geofences (
	id INTEGER NOT NULL AUTO_INCREMENT,
	name VARCHAR(80) NOT NULL,
	lat DOUBLE NOT NULL,
	lng DOUBLE NOT NULL,
	radius_m INTEGER NOT NULL,
	alert_on VARCHAR(10) NOT NULL,
	PRIMARY KEY (id)
)ENGINE=InnoDB CHARSET=utf8mb4;


CREATE TABLE users (
	id INTEGER NOT NULL AUTO_INCREMENT,
	name VARCHAR(100) NOT NULL,
	email VARCHAR(190) NOT NULL,
	password_hash VARCHAR(255) NOT NULL,
	`role` VARCHAR(20) NOT NULL,
	active BOOL NOT NULL,
	created_at DATETIME(3) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (email)
)ENGINE=InnoDB CHARSET=utf8mb4;


CREATE TABLE vehicles (
	id INTEGER NOT NULL AUTO_INCREMENT,
	name VARCHAR(80) NOT NULL,
	plate VARCHAR(20) NOT NULL,
	vin VARCHAR(17),
	make VARCHAR(50) NOT NULL,
	model VARCHAR(50) NOT NULL,
	year INTEGER NOT NULL,
	fuel_type VARCHAR(10) NOT NULL,
	status VARCHAR(10) NOT NULL,
	driver_id INTEGER,
	speed_limit_kmh INTEGER NOT NULL,
	service_interval_km INTEGER NOT NULL,
	last_service_km DOUBLE NOT NULL,
	last_service_date DATE,
	insurance_expiry DATE,
	device_id VARCHAR(40) NOT NULL,
	key_version INTEGER NOT NULL,
	simulated BOOL NOT NULL,
	created_at DATETIME(3) NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (plate),
	UNIQUE (vin),
	FOREIGN KEY(driver_id) REFERENCES drivers (id) ON DELETE SET NULL,
	UNIQUE (device_id)
)ENGINE=InnoDB CHARSET=utf8mb4;


CREATE TABLE alerts (
	id INTEGER NOT NULL AUTO_INCREMENT,
	vehicle_id INTEGER NOT NULL,
	type VARCHAR(30) NOT NULL,
	severity VARCHAR(10) NOT NULL,
	message VARCHAR(255) NOT NULL,
	lat DOUBLE,
	lng DOUBLE,
	created_at DATETIME(3) NOT NULL,
	resolved_at DATETIME(3),
	acknowledged_at DATETIME(3),
	acknowledged_by INTEGER,
	PRIMARY KEY (id),
	FOREIGN KEY(vehicle_id) REFERENCES vehicles (id) ON DELETE CASCADE,
	FOREIGN KEY(acknowledged_by) REFERENCES users (id) ON DELETE SET NULL
)ENGINE=InnoDB CHARSET=utf8mb4;

CREATE INDEX ix_alerts_created ON alerts (created_at);
CREATE INDEX ix_alerts_vehicle_type ON alerts (vehicle_id, type, resolved_at);

CREATE TABLE commands (
	id INTEGER NOT NULL AUTO_INCREMENT,
	vehicle_id INTEGER NOT NULL,
	user_id INTEGER,
	type VARCHAR(20) NOT NULL,
	params JSON NOT NULL,
	status VARCHAR(10) NOT NULL,
	detail VARCHAR(255),
	created_at DATETIME(3) NOT NULL,
	sent_at DATETIME(3),
	completed_at DATETIME(3),
	PRIMARY KEY (id),
	FOREIGN KEY(vehicle_id) REFERENCES vehicles (id) ON DELETE CASCADE,
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE SET NULL
)ENGINE=InnoDB CHARSET=utf8mb4;

CREATE INDEX ix_commands_vehicle_status ON commands (vehicle_id, status);

CREATE TABLE geofence_presence (
	geofence_id INTEGER NOT NULL,
	vehicle_id INTEGER NOT NULL,
	PRIMARY KEY (geofence_id, vehicle_id),
	FOREIGN KEY(geofence_id) REFERENCES geofences (id) ON DELETE CASCADE,
	FOREIGN KEY(vehicle_id) REFERENCES vehicles (id) ON DELETE CASCADE
)ENGINE=InnoDB CHARSET=utf8mb4;


CREATE TABLE maintenance (
	id INTEGER NOT NULL AUTO_INCREMENT,
	vehicle_id INTEGER NOT NULL,
	type VARCHAR(20) NOT NULL,
	description VARCHAR(255) NOT NULL,
	service_date DATE NOT NULL,
	odometer_km DOUBLE NOT NULL,
	cost DOUBLE,
	vendor VARCHAR(100),
	PRIMARY KEY (id),
	FOREIGN KEY(vehicle_id) REFERENCES vehicles (id) ON DELETE CASCADE
)ENGINE=InnoDB CHARSET=utf8mb4;


CREATE TABLE trips (
	id INTEGER NOT NULL AUTO_INCREMENT,
	vehicle_id INTEGER NOT NULL,
	driver_id INTEGER,
	started_at DATETIME(3) NOT NULL,
	ended_at DATETIME(3),
	start_lat DOUBLE NOT NULL,
	start_lng DOUBLE NOT NULL,
	end_lat DOUBLE NOT NULL,
	end_lng DOUBLE NOT NULL,
	distance_km DOUBLE NOT NULL,
	max_speed_kmh DOUBLE NOT NULL,
	idle_seconds DOUBLE NOT NULL,
	harsh_brakes INTEGER NOT NULL,
	harsh_accels INTEGER NOT NULL,
	speeding_events INTEGER NOT NULL,
	energy_used_pct DOUBLE NOT NULL,
	score INTEGER,
	PRIMARY KEY (id),
	FOREIGN KEY(vehicle_id) REFERENCES vehicles (id) ON DELETE CASCADE,
	FOREIGN KEY(driver_id) REFERENCES drivers (id) ON DELETE SET NULL
)ENGINE=InnoDB CHARSET=utf8mb4;

CREATE INDEX ix_trips_start ON trips (started_at);
CREATE INDEX ix_trips_vehicle_start ON trips (vehicle_id, started_at);

CREATE TABLE vehicle_state (
	vehicle_id INTEGER NOT NULL,
	last_seen DATETIME(3),
	lat DOUBLE,
	lng DOUBLE,
	speed_kmh DOUBLE NOT NULL,
	heading DOUBLE NOT NULL,
	ignition BOOL NOT NULL,
	locked BOOL,
	climate_on BOOL,
	climate_temp_c DOUBLE,
	odometer_km DOUBLE NOT NULL,
	energy_pct DOUBLE,
	battery_v DOUBLE,
	coolant_c DOUBLE,
	tyre_fl_psi DOUBLE,
	tyre_fr_psi DOUBLE,
	tyre_rl_psi DOUBLE,
	tyre_rr_psi DOUBLE,
	fault_code VARCHAR(10),
	PRIMARY KEY (vehicle_id),
	FOREIGN KEY(vehicle_id) REFERENCES vehicles (id) ON DELETE CASCADE
)ENGINE=InnoDB CHARSET=utf8mb4;


CREATE TABLE positions (
	id BIGINT NOT NULL AUTO_INCREMENT,
	trip_id INTEGER NOT NULL,
	ts DATETIME(3) NOT NULL,
	lat DOUBLE NOT NULL,
	lng DOUBLE NOT NULL,
	speed_kmh DOUBLE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(trip_id) REFERENCES trips (id) ON DELETE CASCADE
)ENGINE=InnoDB CHARSET=utf8mb4;

CREATE INDEX ix_positions_trip_ts ON positions (trip_id, ts);
CREATE INDEX ix_positions_ts ON positions (ts);
