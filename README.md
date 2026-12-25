# AI Agent Email Dispatcher

A business email tool that drafts with AI, personalises for each recipient, and sends only after a person has reviewed and approved the result.

Google Gemini writes the first draft through a [LangGraph](https://github.com/langchain-ai/langgraph) workflow. You edit it, choose a layout, check exactly what each person will receive, and approve it. The app then sends through your own SMTP account and reports what happened to every email.

![Preview and approval](docs/screenshots/preview.png)

## Business use cases

- Introduce your business to people who asked to hear from you
- Follow up with customers after a call or a meeting
- Send project updates to clients and stakeholders
- Send a small newsletter to subscribers
- Send service proposals that mention each client's company

It is made for small, permission-based lists. It is not a bulk marketing platform.

## Features

| Area | What it does |
|---|---|
| **Recipients** | Type them in or import TXT and CSV. Accepts `Name <email>`, `Name email` and plain addresses. Validates syntax, removes duplicates, reports invalid entries, and supports search, editing and removal. |
| **Suppression list** | People on it are skipped in every campaign. It is checked when you preview and again just before each send. |
| **Content** | Generate from a prompt in four tones, or provide exact content. Edit, regenerate, or go back to the previous draft. |
| **Personalisation** | `[Recipient Name]`, `[Recipient First Name]`, `[Recipient Email]`, `[Your Name]`, `[Your Title/Company]`, and any extra CSV column, such as `[Recipient Company]`. |
| **Templates** | Five business layouts plus the simple default. Paste or upload your own HTML with `{{content}}`, then validate, save and reuse it. |
| **Signature** | Name, title, company, links, email and an optional photo. Save as many as you need. |
| **Attachments** | Images, PDF, Word, Excel, PowerPoint, TXT and CSV, checked by content as well as name. Images can appear inside the email. AI images are optional. |
| **Preview** | Final subject, HTML and plain text for any recipient, in desktop and mobile width. |
| **Approval** | Sending needs explicit approval. Any change withdraws it, and each approval works once. |
| **Sending** | Verified TLS, connection test, test email, limits per run and per 24 hours, and safe retries. |
| **Report** | Accepted, failed, unknown, skipped, pending and duplicate counts with reasons, plus CSV export. |
| **Dry run** | On by default. Builds every email and sends nothing. |

## Screenshots

All of these come from the running app, using made-up recipients and dry-run mode.

| Dashboard | Recipients |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Recipients](docs/screenshots/recipients.png) |

| Email content | Theme and signature |
|---|---|
| ![Email content](docs/screenshots/content.png) | ![Theme and signature](docs/screenshots/theme.png) |

| Approval | Sending report |
|---|---|
| ![Approval](docs/screenshots/approval.png) | ![Sending report](docs/screenshots/report.png) |

## Architecture

```mermaid
flowchart LR
    UI["Streamlit pages<br/>app.py, ui/"]
    subgraph Draft["LangGraph drafting workflow"]
        A[generate_content] --> B[create_image_prompt] --> C[generate_image]
    end
    UI --> Draft
    Draft --> Gemini[(Google Gemini)]
    UI --> Plan["Plan<br/>frozen copy of the campaign"]
    Plan --> Approval{"Approved<br/>by a person?"}
    Approval -- yes, once --> Runner["Campaign runner<br/>background thread"]
    Runner --> DB[("SQLite<br/>suppression list, send ledger")]
    Runner -- live --> SMTP[("Your SMTP server<br/>TLS")]
    Runner -- dry run --> Nothing["Build only, send nothing"]
    Runner --> Report[Sending report]
```

The AI workflow ends at a draft and has no access to the SMTP account.

| Path | Purpose |
|---|---|
| `app.py`, `ui/` | Streamlit interface |
| `graph.py`, `nodes.py`, `state.py` | LangGraph workflow and Gemini calls |
| `dispatcher/recipients.py` | Parsing, validation, duplicates |
| `dispatcher/personalization.py` | Placeholders |
| `dispatcher/templates.py`, `html_safety.py`, `signature.py` | Layouts, HTML sanitising, signatures |
| `dispatcher/campaign.py` | Plan, rendering, approval, MIME message |
| `dispatcher/mailer.py`, `runner.py` | SMTP, retries, limits, background sending |
| `dispatcher/storage.py`, `report.py` | Local database, report and CSV export |

## Email workflow

1. **Configuration**: sender details, SMTP account, limits, Gemini key
2. **Recipients**: add or import people, and manage the suppression list
3. **Email content**: generate or write the subject and body
4. **Theme and styling**: choose a template and signature
5. **Attachments**: optional files and images
6. **Preview and approval**: check each recipient's version, send yourself a test, approve
7. **Sending report**: follow progress and download the CSV

What happens after each SMTP result:

| Result | Action |
|---|---|
| Accepted | Recorded. The same subject and text will not go to that person again unless you allow it. |
| Temporary refusal, or connection lost before sending | Retried after 5 seconds, then 15, up to your retry limit |
| Permanent refusal | Marked as failed, not retried |
| Connection lost while the message was being handed over | Marked as **Outcome unknown** and never repeated automatically |
| Provider limit reached, or sign-in refused | The run stops and everyone left stays pending |

## Installation

Requires Python 3.11 or newer.

```bash
git clone https://github.com/mirzaasadijaz/AI-Agent-Email-Dispatcher.git
cd AI-Agent-Email-Dispatcher
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # Windows: copy .env.example .env
streamlit run app.py
```

Open <http://localhost:8501>.

With Docker:

```bash
cp .env.example .env
docker compose up --build
```

## Environment configuration

Everything here is optional, and most of it can also be set in the app.

| Variable | Description | Default |
|---|---|---|
| `GOOGLE_API_KEY` | Gemini key, only for AI writing and images | |
| `GEMINI_TEXT_MODEL` | Text model | `gemini-flash-latest` |
| `GEMINI_IMAGE_MODEL` | Image model | `gemini-nano-banana-3` |
| `SMTP_EMAIL`, `SMTP_PASSWORD` | Sender account. Gmail needs an [App Password](https://support.google.com/accounts/answer/185833). | |
| `SMTP_SERVER`, `SMTP_PORT` | SMTP server | `smtp.gmail.com`, `587` |
| `SMTP_SECURITY` | `STARTTLS` or `SSL` | `STARTTLS` |
| `SMTP_TIMEOUT` | Seconds | `30` |
| `DRY_RUN` | Starting mode | `true` |
| `FORCE_DRY_RUN` | Locks dry run on, useful for public demos | `false` |
| `MAX_EMAILS_PER_RUN` | Limit per campaign run | `50` |
| `MAX_EMAILS_PER_DAY` | Limit per sender in any 24 hours | `200` |
| `SEND_DELAY_SECONDS` | Pause between emails | `2` |
| `MAX_RETRIES` | Retries after a temporary refusal | `2` |
| `APP_ACCESS_PASSWORD` | Asks visitors for a password | |
| `DISPATCHER_DATA_DIR` | Folder for the local database | `data` |

## Usage

1. Keep **Dry run** on for your first campaign.
2. Import [`examples/recipients.csv`](examples/recipients.csv), or type a few addresses.
3. Write or generate the email, then choose a template.
4. In **Preview and approval**, look at a few recipients, tick the confirmation, approve, and run it.
5. When the report looks right, turn off dry run, use **Test connection**, and send yourself a test email.
6. Approve again and send. Turning off dry run is a change, so the earlier approval no longer counts.

Recipient formats:

```text
Abdullah <abdullah@example.com>
Sara sara@example.com
jane@example.com
```

```csv
Name,Email,Company
Abdullah,abdullah@example.com,Example Ltd
```

A custom theme needs `{{content}}`, written exactly like that. `{{signature}}`, `{{subject}}`, `{{company}}` and `{{year}}` are optional.

## Testing

```bash
pip install -r requirements-dev.txt
ruff check .
pytest
```

The suite has 193 tests. Gemini is always mocked. SMTP is mocked too, except for two tests that use a temporary TLS mail server on your own machine. Any attempt to connect elsewhere fails the test. GitHub Actions runs the suite on Python 3.11 and 3.13 and checks that the Docker image starts.

## Security

- **Secrets**: read from the environment or typed for one session. Environment values are never sent to the browser, and the SMTP password is used only with the server and account it was set for.
- **TLS**: required, with certificate checks. There is no unencrypted option.
- **Header injection**: line breaks are refused or removed in subjects, names and addresses.
- **HTML**: the finished email is cleaned with an allow-list, and previews run in a sandboxed frame without scripts.
- **Uploads**: checked for type, content and size. Documents with macros are refused.
- **Logs**: keys, passwords and addresses are masked.
- **Stored data**: recipients, drafts and reports stay in memory for the session. The database keeps your templates, signatures and suppression list. The send ledger holds only salted hashes, for one year.
- **CSV export**: cells that could run as spreadsheet formulas are neutralised.

## Deployment

The app has no user accounts. Everyone who can open it shares the same sender account, templates and suppression list.

- **On your own computer**: use the commands above. Docker Compose makes the app available only on that computer.
- **On a server**: set `APP_ACCESS_PASSWORD`, put the app behind HTTPS (for example Caddy or nginx with WebSocket support), and keep the `/app/data` volume. Without that volume, the suppression list and duplicate protection are lost on restart.
- **As a public demo**: set `FORCE_DRY_RUN=true` and leave out the SMTP and Gemini credentials.
- Run one instance per data folder.

The image on Docker Hub, [`mirzaasadijaz/ai-email-dispatcher`](https://hub.docker.com/r/mirzaasadijaz/ai-email-dispatcher), is published by hand and can be older than this code. Build locally to get the current version.

## Limitations

- "Accepted by SMTP" means your mail server took the message. The app cannot see inbox delivery, later bounces or opens.
- Opt-outs are manual. Add people who ask to stop to the suppression list.
- Reports last for the session, so download the CSV if you need to keep it.
- A run continues if you close the tab, but not if the server stops. Anything interrupted mid-send is treated as unknown and is not repeated.
- Limits count only what this app sends. [Gmail's own limits](https://support.google.com/mail/answer/22839) still apply to the whole account.
- Addresses with non-English characters before the `@` are not supported.
- Email programs differ. Send yourself a test before an important campaign.
- AI drafts can contain mistakes, so read them before you approve.

Only email people who agreed to hear from you, and follow the laws that apply to you, such as GDPR or CAN-SPAM.

## Author

**Asad Ijaz**, Data Scientist

[Portfolio](https://asadijaz.xyz) · [GitHub](https://github.com/mirzaasadijaz) · [LinkedIn](https://www.linkedin.com/in/asad-ijaz-data-scientist/)
