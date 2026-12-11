from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central app config, populated from environment variables / .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # App
    app_name: str = "Wave-Parity Invoice App"
    environment: str = "development"
    debug: bool = True

    # Database: MongoDB. MONGODB_URL from Atlas (mongodb+srv://...) or a local
    # mongodb://localhost:27017. MONGODB_DB = database name (empty: the one in
    # the URL, else "invoice_app").
    mongodb_url: str = "mongodb://localhost:27017"
    mongodb_db: str = ""
    # Old Postgres database: only read by `python -m app.scripts.pg_to_mongo`
    # (copies the data over once).
    database_url: str = "postgresql://postgres:postgres@localhost:5432/invoice_app"

    # Auth
    jwt_secret_key: str = "change-me-in-.env"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24  # 24 hours

    # Daily notification checks (due soon, overdue, contracts, missing timesheets).
    # They also run by themselves when someone opens the app; an outside cron
    # (Render Cron Job / cron-job.org) can call POST /api/cron/daily-checks with
    # the header "X-Cron-Secret: <this>". Empty = that URL is switched off.
    cron_secret: str = ""

    # Payment reminders go out once a day, from this hour on, in this time zone
    reminders_timezone: str = "Asia/Kolkata"
    reminders_hour: int = 9

    # Platform admin (/admin): emails, comma separated, that may see every
    # business's counts (never their invoices or customers) and pause accounts.
    platform_admin_emails: str = ""

    # CORS
    frontend_origin: str = "http://localhost:5173"

    # AI extraction of customer documents. Leave the key empty to switch it off
    # (uploads still work; files just stop at "Text ready").
    llm_provider: str = "groq"  # "groq" | "anthropic"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"  # reads text
    groq_vision_model: str = "qwen/qwen3.8-27b"  # reads scanned pages / photos
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    llm_timeout_seconds: int = 120

    # In-app assistant, Level 2: when its own matcher isn't sure, a small LLM
    # only works out WHAT was asked (never sees invoice data). Uses the same
    # GROQ_API_KEY / ANTHROPIC_API_KEY as above. "off" = never call an LLM.
    assistant_llm_provider: str = "groq"  # "groq" | "anthropic" | "off"
    assistant_llm_model: str = ""  # empty = llama-3.1-8b-instant (Groq) / claude-haiku-5-5 (Anthropic)
    assistant_llm_timeout_seconds: int = 12

    # Exchange rates for foreign-currency invoices (ECB rates via Frankfurter,
    # free, no key). Set FX_API_URL= (empty) to turn automatic rates off.
    fx_api_url: str = "https://api.frankfurter.dev/v1"
    fx_timeout_seconds: int = 10

    # Timesheets by email (IMAP). Leave IMAP_HOST empty to switch it off.
    # Use an app password, never the account's normal password. Only the one
    # folder / Gmail label below is read.
    imap_host: str = ""  # e.g. imap.gmail.com
    imap_port: int = 993
    imap_user: str = ""
    imap_password: str = ""
    imap_folder: str = "Timesheets"
    imap_poll_minutes: int = 3
    # Take mail only when the mail server confirms the sender (DMARC / SPF / DKIM).
    imap_require_verified_sender: bool = True
    # Mailboxes can also be connected on Bill from Timesheets (email + app
    # password, stored encrypted). Optional own key for that; by default it's
    # derived from JWT_SECRET_KEY.
    encryption_key: str = ""
    email_poller: bool = True  # background checks (switched off in tests)

    @field_validator("database_url")
    @classmethod
    def _sqlalchemy_scheme(cls, v: str) -> str:
        # Hosts like Render give "postgres://...", which SQLAlchemy doesn't accept.
        return "postgresql://" + v[len("postgres://"):] if v.startswith("postgres://") else v


settings = Settings()
