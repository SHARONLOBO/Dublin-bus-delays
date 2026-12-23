# Deploy and run, step by step

Do Part A on your own computer first. Once it works, use Part B to move it to a small server so it collects
day and night. All commands are run in a terminal inside the project folder.

- [Part A: run it on your computer](#part-a-run-it-on-your-computer)
- [Part B: run it 24/7 on a server](#part-b-run-it-247-on-a-server)
- [Part C: look after it](#part-c-look-after-it)
- [If something goes wrong](#if-something-goes-wrong)

## Part A: run it on your computer

### 1. Get a free API key

1. Go to <https://developer.nationaltransport.ie> and sign up.
2. Confirm your email, sign in, and subscribe to the GTFS-Realtime API.
3. Your profile shows a primary and a secondary key. Copy either one.

### 2. Install Docker

- **Windows or Mac:** install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and start it.
  In Settings > Resources, allow at least 4 GB of memory.
- **Linux:** follow [Docker Engine](https://docs.docker.com/engine/install/), including the Compose plugin.

Check it: `docker compose version` should print a version number.

### 3. Create your settings file

Unzip the project, open a terminal in the `dublin-bus-delays` folder, and run:

```bash
docker run --rm -it -v "${PWD}:/work" python:3.12-slim python /work/scripts/make_env.py
```

Paste your key when asked. This writes `.env` with your key and random passwords. Never share or commit it.

(In the old Windows Command Prompt, use PowerShell instead.)

### 4. Try the demo (optional, no key needed)

This builds 10 days of made-up data in a separate database, so you can see every page working today.

```bash
docker compose build
docker compose run --rm demo
docker compose --profile demo up -d dashboard-demo
```

The middle command takes 10 to 20 minutes. Then open <http://localhost:8502>. When you are finished:

```bash
docker compose --profile demo rm -sf dashboard-demo
```

### 5. Start the real thing

```bash
docker compose up -d --build
```

The first start downloads and builds everything, which takes several minutes. Then watch the collector:

```bash
docker compose logs -f collector
```

It loads the timetable first, which takes a few minutes. After that you should see a line like this every
65 seconds, with your own numbers (press Ctrl+C to stop watching; the collector keeps running):

```
trips=1450 dublin=820 matched=815 running=610 stops=1300 in 1400ms
```

`matched` should be close to `dublin`. If it is, collection works.

### 6. Open it

| What | Address | Login |
|---|---|---|
| Dashboard | <http://localhost:8501> | none |
| Airflow | <http://localhost:8080> | `admin`, password is `AIRFLOW_ADMIN_PASSWORD` in `.env` |

### 7. Know what to expect

| After | You will see |
|---|---|
| A few minutes | The Live page fills with buses |
| The next 10 past the hour | The Routes page starts to fill |
| 3 days with buses running | The first model trains at 03:20 that night |
| 2 weeks | Route rankings and predictions worth quoting |

Until there is enough data, `train_model` and `score` show as **skipped** in Airflow. That is normal.

**Collecting over Christmas and New Year:** Dublin Bus runs no services on 25 December and changes its
timetable around the holidays. Collect it anyway, but wait until you have two weeks of ordinary January
service before you quote results. To judge January alone, start fresh then (see
[Start again](#start-again)).

## Part B: run it 24/7 on a server

A laptop that sleeps leaves gaps in the data. Any small Linux server fixes that.

### 1. Rent a server

Choose **Ubuntu 24.04** with at least **2 CPUs, 4 GB of memory and 40 GB of disk** from any provider
(Hetzner, DigitalOcean, AWS Lightsail, Azure and so on). Add your SSH key when you create it.

### 2. Install Docker on it

```bash
ssh root@YOUR_SERVER_IP
curl -fsSL https://get.docker.com | sh
```

### 3. Copy the project across

From your own computer, in the folder that **contains** `dublin-bus-delays`:

```bash
scp -r dublin-bus-delays root@YOUR_SERVER_IP:/opt/
```

This copies your `.env` too, so the server uses the same key. **Stop the copy on your computer first**
(`docker compose down`): both would share one key, and the NTA allows one call a minute per key.

### 4. Start it

```bash
ssh root@YOUR_SERVER_IP
cd /opt/dublin-bus-delays
docker compose up -d --build
docker compose logs -f collector
```

It restarts by itself after a crash or reboot.

To keep what you already collected, follow [Back up and restore](#back-up-and-restore) before this step.

### 5. Open it from your computer

Nothing is open to the internet by default. Use an SSH tunnel, and leave it running while you browse:

```bash
ssh -L 8501:localhost:8501 -L 8080:localhost:8080 root@YOUR_SERVER_IP
```

Then use <http://localhost:8501> and <http://localhost:8080> as before.

### 6. Make the dashboard public (optional)

For a link you can put on a CV, you need a domain name.

1. Add a DNS **A record** pointing your domain, such as `buses.example.com`, at the server's IP address.
2. In `.env` on the server, set `DOMAIN=buses.example.com`.
3. Allow ports 80 and 443 in your provider's firewall.
4. Run `docker compose --profile public up -d`.

HTTPS certificates are set up for you. Only the dashboard is published; it connects with a read-only database
login. Airflow and the database stay private. Keep the NTA credit at the bottom of each page: their terms
require it.

## Part C: look after it

### Check on it

The **Model and data** page shows how many polls succeeded each day (about 1,300 is a full day). In Airflow,
a red `hourly_transform` means no data has arrived for 15 minutes.

Disk use depends on how many buses run. Allow a few GB a week at first; it slows once raw rows older than
30 days start to be deleted. Check with `docker system df -v`.

### Useful commands

```bash
docker compose ps                                   # what is running
docker compose logs --tail 50 collector             # recent activity
docker compose stop                                 # pause everything, keep data
docker compose up -d                                # start again
docker compose exec postgres psql -U busdelay       # query the database yourself
```

Train a model now instead of waiting for 03:20 (it skips unless there are 3 days of data):

```bash
docker compose exec airflow-scheduler airflow dags trigger nightly
```

After changing code or `.env`: `docker compose up -d --build`.

### Back up and restore

```bash
# Back up
docker compose exec postgres pg_dump -U busdelay -Fc -f /tmp/busdelay.dump busdelay
docker compose cp postgres:/tmp/busdelay.dump ./busdelay.dump
```

To restore on a new machine, copy `busdelay.dump` into the project folder, then:

```bash
docker compose up -d postgres
docker compose cp ./busdelay.dump postgres:/tmp/busdelay.dump
docker compose exec postgres pg_restore -U busdelay -d busdelay --clean --if-exists /tmp/busdelay.dump
docker compose up -d --build
```

Trained models are not in the backup; the next nightly run makes a new one.

### Start again

This **permanently deletes everything collected**, so back up first:

```bash
docker compose down -v
docker compose up -d
```

## If something goes wrong

Start with the built-in check. It tests the database, timetable download, API key and live feed in turn:

```bash
docker compose stop collector
docker compose run --rm collector python -m busdelay.doctor
docker compose start collector
```

Wait a minute between stopping the collector and running the check, or the feed may refuse the call.

| You see | Do this |
|---|---|
| `NTA_API_KEY is empty` | Put the key in `.env`, then `docker compose up -d` |
| `HTTP 401` or `403` | The key is wrong, or you have not subscribed to the API on the portal. |
| `HTTP 429` | Something else is using your key, such as a second copy. The collector slows down and recovers by itself. |
| `matched` is far below `dublin` | The timetable is out of date. The hourly check reloads it; to do it now: `docker compose exec collector python -m busdelay.gtfs_static --force` |
| `No operator matches AGENCY_PATTERN` | The NTA renamed an operator. The message lists the names; change `AGENCY_PATTERN` in `.env`. |
| `password authentication failed` | `.env` changed after the database was created. Put the old passwords back, or start again. |
| `port is already allocated` | Another program uses 5432, 8080 or 8501. In `docker-compose.yml`, change the middle number, such as `127.0.0.1:5433:5432`. |
| Containers stop with exit code 137 | Not enough memory. Give Docker at least 4 GB. |
| The map has no background | The map tiles come from the internet; check your connection or ad blocker. |
