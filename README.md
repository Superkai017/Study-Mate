# Study-Mate (rean-mate)

Telegram AI agent for class deadlines and schedules.

A personal Telegram bot for one student at AUPP. It knows the class timetable
and Canvas deadlines, sends reminders before things are due, and answers quick
questions such as "what's due before Friday?". It runs as one Python process on
a laptop and replies only to its owner's Telegram account.

> Status: early. `canvas.py` (Canvas API check) works. The bot
> (`src/telegram_bot/bot.py`) is not written yet.

## What v1 does

- `/today`, `/week` and `/due` commands.
- Reminders 1 day and 2 hours before each deadline, plus a 7:00 morning summary.
- Custom reminders in plain language: "Remind me to email my advisor Friday at 9".
- Free-text questions answered from your own timetable and deadlines.
- Replies only to the configured Telegram user ID.

Later, only if needed: questions about AUPP policy from the student handbook
(RAG), and Canvas submission status through the Canvas API.

## How it works

| Part      | Approach |
|-----------|----------|
| Telegram  | `python-telegram-bot` with long polling. Its `JobQueue` sends reminders, so reminders do not depend on the AI. |
| Timetable | `timetable.yaml`, copied from the class schedule (Notion, or a once-a-term SIS export). |
| Deadlines | Canvas calendar feed (iCal link), fetched every few hours and parsed with `icalendar`. No API token needed. |
| Storage   | One SQLite file: `deadlines` (uid, course, title, due_at, done) and `reminders` (text, remind_at, sent). |
| AI        | One model call with three tools: `get_schedule`, `get_deadlines`, `add_reminder`. |
| Time      | Stored in UTC, shown in Phnom Penh time (`Asia/Phnom_Penh`). |

## Roadmap

| Weekend | Build                      | Done when |
|---------|----------------------------|-----------|
| 1       | Bot and timetable          | `/today` and `/week` answer from `timetable.yaml` |
| 2       | Canvas feed and reminders  | `/due` shows real deadlines; reminders and the 7:00 summary arrive |
| 3       | AI with tools              | "What's due before Friday?" and "remind me to ... at 3pm" work |

## Setup

### 1. Create the virtual environment

Use Python 3.13 (Windows, PowerShell):

```powershell
py -3.13 -m venv "Ai enginner venv"
& ".\Ai enginner venv\Scripts\Activate.ps1"
python -m pip install --upgrade pip
pip install -r requirements.txt
```

The folder name contains spaces, so always quote the path.

### 2. Install the CUDA build of PyTorch (NVIDIA GPU only)

`pip install -r requirements.txt` installs the CPU-only build of PyTorch.
To run models on an NVIDIA GPU, replace it with the CUDA build:

```powershell
pip install torch==2.16.0+cu132 --index-url https://download.pytorch.org/whl/cu132 --extra-index-url https://pypi.org/simple
```

This works on native Windows; WSL is not needed. pip installs the CUDA
libraries (`nvidia-*`, `cuda-toolkit`) as dependencies, so only a recent NVIDIA
driver is required (check with `nvidia-smi`). Do not add `--no-deps`: the
CUDA build fails without those dependencies.

If you change the PyTorch version, pick a matching CUDA index from
https://download.pytorch.org/whl/torch/.

Verify that PyTorch sees the GPU:

```powershell
python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

The output must show `True` and your GPU name. Skip this step on machines
without an NVIDIA GPU; the CPU build works, only slower.

### 3. Configure secrets

Create a `.env` file in the project root. It is ignored by git; never commit it.

```
CANVAS_API_TOKEN=your-canvas-token
```

Optional: `CANVAS_BASE_URL` overrides the default Canvas URL
(`https://aupp.instructure.com`).

The bot will also need these values (names to be fixed when `bot.py` is written):
Telegram bot token, your Telegram user ID, the Canvas calendar feed link, and
`GROQ_API_KEY` and `GROQ_MODEL`. The bot uses open-weight models on Groq's free
tier (key at https://console.groq.com). Pick a model with tool calling from
https://console.groq.com/docs/models.

**Warning:** The Canvas calendar feed link opens your calendar without a
password. Treat it like a password and keep it only in `.env`.

## Usage

```powershell
python canvas.py                              # courses grouped by term
python canvas.py COURSE_ID                    # graded assignments with your scores
python canvas.py COURSE_ID ASSIGNMENT_ID      # one assignment and its submissions
```

## Running it

The bot runs on your laptop, and reminders arrive only while it is running.
For always-on use, run it as a systemd service on a small server (for example
an Oracle Cloud free-tier VM; Oracle may reclaim a VM that is idle for 7 days).
