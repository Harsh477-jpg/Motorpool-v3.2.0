# Motorpool

A connected-vehicle dashboard for a company fleet, in the spirit of apps like Hyundai Blue Link and Toyota i-Connect. It is an original app and is not connected to either service.

- **Frontend:** React, TypeScript, Vite, Leaflet
- **Backend:** Python, FastAPI, SQLAlchemy
- **Database:** MySQL 8
- **Phones:** any browser, or the Android app in `android/`

![Live map](docs/live.png)

![Approvals](docs/approvals.png)

![Ready for real use](docs/setup.png)

## The launch version

A real fleet starts with the launch version, which shows only what a fleet needs from its first day:

- the live map, trips with route replay, and the trip list as a file for Excel
- vehicles, drivers and their documents, with import from Excel
- alerts for speeding, a lost signal, and expiring licences, insurance and permits
- administrators, who can change everything, and viewers, who can only look
- trips from the Android app with the screen off, after the driver accepts a notice

An administrator switches the rest on under **Settings, Features**, and off again in the same place: remote control, vehicle condition, zones, fuel, maintenance, reports, working hours, branches, managers, sign-up, SMS and WhatsApp. Nothing is deleted while it is switched off. In the table below, these parts have a star.

## What it does

| Area | Details |
|---|---|
| Live map | Position, speed and status of every vehicle, refreshed every 3 seconds |
| Remote control * | Lock, unlock, engine start and stop, climate, horn and lights. Unlocking and engine commands are refused while moving, and unanswered commands expire after 2 minutes |
| Vehicle health * | Fuel or charge, tyre pressure, battery, coolant, fault codes, service and insurance dates |
| Trips | Recorded from ignition on to off, with route replay, idling, harsh driving, a score and CSV export. A trip whose tracker goes silent ends after 30 minutes, at its last reading |
| Alerts | In the app, as notifications on phones and computers, and by email, SMS or WhatsApp, with each person choosing what they get. Speeding, low fuel, low tyre pressure, weak battery, overheating, fault codes, zone entry and exit, lost signal, driving outside working hours, service and insurance due, documents and driving licences expiring. The launch version raises only speeding, lost signal, doubtful position and expiry alerts, and sends notifications and email |
| Genuine records | Number plates, chassis numbers, licence numbers, phone numbers and fuel bills are checked as they are entered. Each vehicle, driver and bill then waits until someone else compares it with a photo of its paper |
| Records | Vehicles, drivers with scores, documents, and with everything switched on also zones, maintenance, fuel bills with economy and reports |
| Corrections * | Maintenance and fuel entries can be edited and deleted, and the odometer set to what the dashboard shows. The service counter follows |
| Import | Vehicles, drivers, fuel bills and people from Excel or CSV |
| Access | People are added by an administrator, or sign up* with a confirmed email address and an administrator's approval. Each person can be signed in on one computer and one phone. Administrator, manager and view-only accounts, limited to a branch if you like. Two-step sign-in, and password reset by email |
| Phones as trackers | A driver opens a link, taps Start trip, and the phone's own GPS does the rest. No account. Each driver accepts a notice first. The Android app also records with the screen off |
| Set-up | A page that shows what is ready for real use and what is left, and a log of who changed what |
| Real trackers | Through [Traccar](https://www.traccar.org/), which understands most GPS trackers |

## Start it with Docker

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) 4.27 or newer.

```
docker compose up --build
```

1. Open <http://localhost:8080>. It asks for a set-up code.
2. In another terminal, in the same folder, run `docker compose logs api`. The code is near the end, on the line that begins with "There is no administrator yet". It has four groups of four characters. Copy yours from there.
3. Enter it with your name, email address and a password of your own. You are now the administrator of an empty fleet.

The code makes sure that only someone who runs the server can become its first administrator. It stops working once there is one.

`docker compose down` stops the app. `docker compose down -v` also **deletes the database** and the key that signs sessions.

## Look around with the demo

```
docker compose -f docker-compose.yml -f docker-compose.demo.yml up --build
```

Open <http://localhost:8090> and sign in with `admin@example.com` and `motorpool-demo`. It has 12 made-up vehicles that drive around Bengaluru, and two weeks of trips. Every email it sends lands in an inbox at <http://localhost:8025>, so you can try signing up without a mail account.

The demo has its own database, apart from the real one. Put nothing real in it, because everyone knows its password.

## Update from an earlier version

Your data is kept, because Docker stores it outside the folder. Stop the old version with `docker compose down`, without `-v`. Back up the database first if it matters:

```
docker compose exec db sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysqldump -umotorpool --no-tablespaces motorpool' > before-update.sql
```

Unpack the new version into a new folder, copy your `.env` file there if you made one, and run `docker compose up --build` in it. On a live server, copy the `backups` folder too. The database updates itself on the first start.

**What changes with version 3.2:**

- **The menu gets shorter**, because your fleet starts with the launch version. Your records of fuel, zones and maintenance are kept. To see them, choose **Settings, Features, Show everything**.
- **A computer and a phone** can be signed in at the same time.
- **Drivers accept a notice** before their next trip by phone. Until then the server records nothing from the phone. Put your company's name in it first, under **Settings**.
- **Install the new Android app**, 1.1, over the old one. Version 1.0 cannot show the notice, so its trips are not recorded.

**What changes with version 3**, if you come from version 2:

- **The demo password stops working.** If your administrator still used it, the app asks for a set-up code as on a first start. Your records stay.
- **Everyone signs in again**, and from now everyone can be signed in on one computer and one phone at most.
- **Your own vehicles, drivers and fuel bills wait for approval.** Vehicles are not tracked and bills are left out of reports until then. Open **Approvals**, add a photo of each paper and approve. Made-up vehicles need no approval, and can be removed under **Settings, Ready for real use**.
- **Tracker links change** if you had not set a `SECRET_KEY` of your own, because the app now makes one. Send drivers their new link from the vehicle's **Tracker** button. Someone with two-step sign-in needs the rescue command further down.

## Who gets in

- **Adding people.** An administrator adds them under **Settings**, and sends each a link to choose a password.
- **Signing up.** Not in the launch version. With everything switched on, people choose **Sign up** on the first page. They enter a code sent to their address, and then an administrator gives them a role under **Approvals**. Throwaway mail services are refused. This needs the email settings below. Without them, an administrator adds people under **Settings**.
- **Only your company.** Set `ALLOWED_EMAIL_DOMAINS=yourcompany.in` in `.env` to accept only such addresses, or `ALLOW_SIGNUP=false` to switch sign-up off.
- **Passwords** need 12 characters with a small letter, a capital letter, a number and a symbol, without your name or common words.
- **One computer and one phone.** Signing in on another computer ends the session on the first, and the same goes for phones. The older one says why. **Settings** shows where you are signed in, and can sign out a lost phone. A new password signs out everything else. Phones that share a trip are not affected.

## Only genuine records

| What | Checked as you type | Then compared with |
|---|---|---|
| Vehicle | Indian plate format, one spelling for each plate, 17-character chassis number, no duplicates | A photo of the registration certificate |
| Driver | Licence number format, a real phone number, a licence that has not expired, no duplicates | A photo of the driving licence |
| Fuel bill | Price for each litre, tank size, odometer against the other bills, no future dates, no bill entered twice | A photo of the bill |
| Position | Jumps faster than 250 km/h are left out and raise an alert. So are places made up by a false-location app, when the driver uses the Android app. Trackers without satellites keep their last sure place | |

- A manager cannot approve what they entered themselves. An administrator can, and the activity log says so.
- Changing what the paper shows, such as the plate, sends the record back for approval.
- The same photo cannot be used for two records.
- Only managers and administrators can open the photos.

These checks show that a number is possible and that a second person saw the paper. They cannot show that the paper is genuine. For that, look the vehicle or licence up at [parivahan.gov.in](https://parivahan.gov.in).

## Set the alerts to fit your vehicles

These need everything switched on, except the speed limit and the odometer.

- **Limits.** Each vehicle has its own limits for tyre pressure, fuel or charge, battery and coolant, at the end of its **Edit** form. They start at values for a car, so change them for trucks and buses.
- **Working hours.** Under **Settings**, choose the days and hours your fleet normally drives, and switch the alert on. It is off at first. A vehicle that may drive at any time can be left out on its **Edit** form.
- **Odometer.** Use the pencil next to it on the vehicle's page. Do this now and then for vehicles tracked by a phone, because distances measured by GPS drift.

## Start it without Docker

You need Python 3.13, Node 22 and MySQL 8.

1. Create the database:

   ```sql
   CREATE DATABASE motorpool CHARACTER SET utf8mb4;
   CREATE USER 'motorpool'@'localhost' IDENTIFIED BY 'motorpool';
   GRANT ALL ON motorpool.* TO 'motorpool'@'localhost';
   ```

2. Start the API, in a first terminal:

   ```
   cd backend
   python -m venv .venv
   .venv\Scripts\activate          (Windows)
   source .venv/bin/activate       (Mac or Linux)
   pip install -r requirements.txt
   uvicorn app.main:app --port 8000
   ```

   The set-up code for the first administrator is in this terminal. For the demo, set `DEMO_DATA=true` in `.env` before the first start, and run `python -m app.simulator` in another terminal.

3. Start the website, in a second terminal, and open <http://localhost:5173>:

   ```
   cd frontend
   npm install
   npm run dev
   ```

## Fill in your fleet

An administrator finds **Settings, Ready for real use**. It lists what is ready and what is left, and can remove made-up vehicles left from an earlier version while keeping your own records.

Fill the lists from Excel with the **Import** buttons under Vehicles, Drivers, Fuel and Settings. Each has a template. If you use branches, add them under Settings before importing. Import and approve drivers and vehicles first, because fuel bills are only taken for approved vehicles.

Imported people have no password yet. If email is set up, each gets an invitation. If not, choose **Help sign in** beside a person and send them the link it makes.

## Track with phones, before you buy trackers

1. Open an approved vehicle and choose **Tracker**.
2. The driver scans the code, or opens the link you send, and taps **Start trip**. They tap **End trip** on arrival.

- Before the first trip, each driver reads and accepts the notice. See below.
- Phones share their location only with addresses that start with `https://`. Use a live server, or the test address below.
- The page must stay open with the screen on, so a holder and a charger help. It pauses when the driver switches to another app.
- Without mobile signal, readings wait on the phone and are sent later.
- To record with the screen off, use the Android app below. On an iPhone, use the free Traccar Client app. See **Connect real trackers**.
- Phones know position and speed only. They cannot report fuel or faults, or control the vehicle.

## The notice for drivers

Drivers must know that they are tracked. Before the first trip by phone, the page and the app show what is recorded, why, who sees it, how long it is kept and what rights the driver has. Nothing is recorded until they accept. The server keeps who accepted, when, and the exact words, and the **Drivers** page shows it.

The standard words are a start, not legal advice. Under **Settings, Notice for drivers**, add your company's name and whom drivers can contact, and have a lawyer read it against the Digital Personal Data Protection Act. You can write it in your drivers' language. When you change it, everyone accepts it again.

Vehicles with a fitted tracker have no screen to show a notice, so let their drivers sign it on paper.

## The Android app

`motorpool.apk` works on Android 8 and newer. Your site offers it to drivers at `/motorpool.apk`, and on the page that opens from a vehicle's link or QR code.

**Install.** Open the file on the phone. Android asks once to allow apps from this source, because it does not come from the Play Store.

- **In the office:** open your site in the phone's browser and choose **Open in the Motorpool app**. Or open the app and enter your site's address. You get the whole tracker, can add photos of papers with the camera, and save files to Downloads.
- **Drivers:** scan the vehicle's QR code with the camera, choose **Open in the Motorpool app**, accept, and tap **Start trip**. The trip goes on with the screen off or in another app, and a notification shows it. Readings without signal wait on the phone.
- **Old phones.** Pages need Android System WebView from 2023 or newer. The app says when it is too old. It updates in the Play Store.
- **To change the address,** hold the app's icon and choose **Change address**.

**Try it on your own Wi-Fi, without a server:**

1. In `.env`, set `WEB_ADDRESS=0.0.0.0` and run `docker compose up -d`. Allow Docker through the firewall for private networks if Windows asks.
2. Find your computer's address with `ipconfig` on Windows. It looks like `192.168.1.5`.
3. In the app, enter `192.168.1.5:8080`. For the driver's part, open the site at that same address on the computer, so that the QR code holds it.

This is without encryption, so do it only on a network you trust. For addresses on the internet the app insists on `https://`.

**Limits.** The app does not show alerts as notifications. Use Chrome on the same phone for those, or email. If trips stop when the screen is off, set the app's battery use to **Unrestricted** in the phone's settings. Some makers, such as Xiaomi, Oppo and Vivo, are strict about this.

**Build it again** after a change:

```
docker run --rm -v "$PWD/android:/src" ubuntu:24.04 bash /src/build.sh
```

**With your address built in,** the app opens your site at once and nobody types anything. Do this once you have a domain name:

```
docker run --rm -e SITE=https://fleet.yourcompany.in -v "$PWD/android:/src" ubuntu:24.04 bash /src/build.sh
```

Then copy `android/out/motorpool.apk` to `frontend/public/` and run `docker compose up -d --build web`. Put your signing key, `motorpool.jks` and `password.txt`, in `android/signing/` first. Phones accept an update only if it has the same key, so keep a safe copy, and never put it in Git. Raise `VERSION_CODE` in `build.sh` for each update.

## A free https address for testing

This needs no server and no domain name. It makes your own computer reachable through [Cloudflare's quick tunnels](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/), so do it only for testing:

1. Start the app and make the first administrator, as above.
2. Run `docker compose --profile share up -d`, then `docker compose logs share`. The address ends in `trycloudflare.com`.

It does not work for the demo. Anyone with the address reaches your sign-in page, and the address changes at each start. Stop it with `docker compose --profile share stop share`.

## Get alerts on phones and computers

Under **Settings**, choose **Switch on** beside "Get alerts as notifications on this device". It is free and needs no account. Do it once on each device.

It works on `http://localhost:8080` and on `https://` addresses. On an iPhone or iPad, first choose Share, then Add to Home Screen, and open Motorpool from there.

## Send alerts by email, SMS and WhatsApp

Copy `.env.example` to `.env`, fill in the part you need, and run `docker compose up -d` again. Then each person chooses what they get under **Settings**, where there is also a button to send a test message.

| Way | What you need |
|---|---|
| Email | An account on any mail server. For Gmail: `smtp.gmail.com`, port 587, and an [app password](https://support.google.com/accounts/answer/185833) |
| SMS | A [Twilio](https://www.twilio.com/) account and number. For Indian numbers, ask about the DLT registration that telecom rules require |
| WhatsApp | A Twilio WhatsApp sender, and an approved message template with one variable |
| Another provider | A small service of yours that accepts `{"channel", "to", "text"}` at `MESSAGE_WEBHOOK_URL` |

Sign-up and password reset use email too. Password reset also needs `PUBLIC_URL`. Without email, an administrator can set a new password under **Settings**.

The same warning about the same vehicle is sent at most once in 30 minutes. Critical alerts always go out.

## Connect real trackers

1. In `.env`, set `GATEWAY_KEY` and `TRACCAR_TOKEN` to two long random values of your own.
2. Start with `docker compose --profile trackers up -d --build`.
3. Point the tracker at your server's public address, usually by an SMS described in its manual. The port depends on the brand: 5023 for GT06 and Concox types, 5027 for Teltonika. For others, find the port in [Traccar's list](https://www.traccar.org/devices/) and add it to `docker-compose.yml`.
4. After its first report, the tracker appears under **Settings**, ready to be linked to a vehicle.

To try this without a tracker, install the Traccar Client app on a phone and use port 5055.

What you see depends on the tracker. Most send position, speed and ignition. Fuel, coolant and fault codes need one that reads the vehicle's own computer.

**Remote control.** With a relay fitted, you can block the engine from starting and allow it again. This is refused while the vehicle moves, or when its last report is more than 2 minutes old, and it is never queued for later. Have the relay fitted professionally. Doors and climate are not supported on real trackers, because that needs hardware made for the vehicle.

A device of your own can also report directly. Open the vehicle, choose **Tracker** for its ID and key, and post to `/api/device/telemetry`. The demo describes all fields at <http://localhost:8090/api/docs>.

## Put it on a live server

You need a Linux server with Docker, and a domain name that points at it. Ports 80 and 443 must be open, and the tracker ports if you use them.

```
./deploy/setup.sh
docker compose up -d --build
```

`setup.sh` asks for the address and makes all the keys. The site then gets its HTTPS certificate by itself, and asks for the set-up code from `docker compose logs api`. Administrators must switch on two-step sign-in before they can change anything. To add real trackers, start with `docker compose --profile trackers up -d --build`.

**Backups** are made every night in `backups/` and kept for 14 days.

```
docker compose exec backup bash /backup.sh now             make one now
./deploy/restore.sh backups/motorpool-....sql.gz           put one back
```

**A copy in a second place.** A backup on the same server is lost with it, so send an encrypted copy elsewhere. It works with Google Drive, Amazon S3, Backblaze B2, another server and [many others](https://rclone.org/overview/), through [rclone](https://rclone.org/):

```
./deploy/offsite.sh setup             asks where, and sends the first copy
./deploy/offsite.sh list              shows the copies there
./deploy/offsite.sh fetch             brings the newest one back into backups/
```

Each new backup follows within 15 minutes, is read back and compared, and is kept for 30 days (`OFFSITE_DAYS`). Names and contents are encrypted before they leave the server. The password is in `.env`, so **keep a copy of `.env` in a password manager**. Without it, nobody can open the copies. **Ready for real use** shows how old the newest copy is.

On a new server: put your `.env` in the folder, start the app, run `./deploy/offsite.sh setup` with the same place and folder, then `./deploy/offsite.sh fetch`, and `./deploy/restore.sh` with the file it names.

Before you use it for real:

- Keep a copy of `.env` somewhere safe.
- Fill in the email settings in `.env`, so that people can sign up and reset passwords.
- Backups hold photos of licences and certificates, so keep them where only a few people can read them.
- The map uses OpenStreetMap's public tiles, which are meant for light use. For a large team, set `VITE_TILE_URL` and `VITE_TILE_ATTRIBUTION` to a paid provider.
- Put your company's name and a contact in the notice for drivers, and check the privacy rules that apply to you.

If the only administrator is locked out: `docker compose exec api python -m app.manage reset-password you@example.com`

Run one API process only. The periodic checks, the messages and the sign-in limit live inside it.

**Notice when the site is down.** Point a free uptime service at `https://your-address/api/health`. It answers 200 while the site and its database work. It has to run somewhere else, because a server cannot report its own failure.

## Put the code on GitHub

The folder already has its history. Make an empty private repository on GitHub, then:

```
git remote add origin https://github.com/your-name/fleet-tracker.git
git push -u origin main
```

## Tests

They need a MySQL database whose name contains `test`, and they wipe it.

```
CREATE DATABASE motorpool_test CHARACTER SET utf8mb4;
GRANT ALL ON motorpool_test.* TO 'motorpool'@'localhost';

cd backend
pip install -r requirements-dev.txt
python -m pytest

cd ../frontend
npm install
npm test
```

On GitHub, `.github/workflows/tests.yml` runs all of these on every change, and also starts the whole app in Docker.

## Where things are

```
backend/app/api/           the API, one file per area
backend/app/features.py    what the launch version leaves out
backend/app/notice.py      what drivers accept before the first trip
backend/app/genuine.py     what counts as a believable plate, licence, bill or password
backend/app/telemetry.py   turns readings into trips and alerts
backend/app/notify.py      email, SMS and WhatsApp
backend/app/gateway.py     real trackers, through Traccar
backend/app/push.py        notifications on phones and computers
backend/app/audit.py       the activity log
backend/app/importer.py    Excel and CSV import
backend/app/access.py      who can see what
backend/app/models.py      database tables
backend/migrations/        database changes, applied when the API starts
backend/app/simulator.py   stand-in for real trackers
frontend/src/pages/        one file per screen
gateway/                   Traccar settings
android/                   the Android app, in Java
deploy/                    live server, HTTPS, backups
```

After changing `models.py`, make a migration and check what it wrote:

```
cd backend
alembic revision --autogenerate -m "what changed"
```

Road data in `backend/app/data/roads.json` is © OpenStreetMap contributors, via Overture Maps Foundation, under the [ODbL](https://opendatacommons.org/licenses/odbl/).
