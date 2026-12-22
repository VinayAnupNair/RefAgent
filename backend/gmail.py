"""Everything that talks to Gmail: sign-in, reading, labelling and replying.

There is no fallback. If Gmail can't be used, calls raise GmailError and the
dashboard shows the problem from status().
"""
import base64
import email
import email.policy
import os
import re
import threading
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import parseaddr
from html.parser import HTMLParser
from pathlib import Path

from google.auth.exceptions import GoogleAuthError, RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from httplib2 import HttpLib2Error

CREDENTIALS_FILE = Path(__file__).parent / "credentials.json"
TOKEN_FILE = Path(__file__).parent / "token.json"
SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]  # read, label and send; can't delete forever
PROCESSED_LABEL = "refagent/processed"
MAX_BODY_CHARS = 20_000

_lock = threading.Lock()
_status = {"connected": False, "problem": "Checking Gmail…", "last_checked": None}
_flow = None  # the sign-in in progress
_other_mail = set()  # ids whose subject was checked and doesn't mention RefAgent


class GmailError(Exception):
    """Gmail couldn't do what was asked. The message is written for the user."""


class GmailDisconnected(GmailError):
    """The sign-in is missing or no longer works, so the user has to connect again."""


def support_email() -> str:
    return os.getenv("SUPPORT_EMAIL", "").strip().lower()


def setup_problem() -> str | None:
    if not CREDENTIALS_FILE.exists():
        return "Add credentials.json to the backend folder (see README)"
    if not support_email():
        return "Set SUPPORT_EMAIL in .env to the demo Gmail address, then restart the backend"
    return None


def set_status(problem: str | None):
    _status.update(connected=problem is None, problem=problem,
                   last_checked=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))


def status() -> dict:
    setup = setup_problem()
    result = {**_status, "support_email": support_email(), "can_connect": setup is None}
    if setup:
        result.update(connected=False, problem=setup)
    return result


# --- Sign-in ---

def start_sign_in(redirect_uri: str) -> str:
    """Return the Google page to send the browser to."""
    global _flow
    if problem := setup_problem():
        raise GmailDisconnected(problem)
    try:
        _flow = Flow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES, redirect_uri=redirect_uri)
    except ValueError:
        raise GmailDisconnected("credentials.json isn't an OAuth client file. Download it again from Google Cloud")
    url, _ = _flow.authorization_url(access_type="offline", prompt="consent", login_hint=support_email())
    return url


def finish_sign_in(state: str, code: str):
    """Exchange Google's code for a token, and keep it only if it's for the demo account."""
    global _flow
    flow, _flow = _flow, None
    if flow is None or state != flow.oauth2session._state:
        raise GmailDisconnected("That sign-in link expired. Connect Gmail again")
    try:
        flow.fetch_token(code=code)
    except Exception as e:  # oauthlib raises many unrelated types here
        raise GmailDisconnected(f"Google sign-in failed: {e}")
    check_account(_build(flow.credentials))
    with _lock:
        TOKEN_FILE.write_text(flow.credentials.to_json(), encoding="utf-8")


def load_credentials() -> Credentials:
    if problem := setup_problem():
        raise GmailDisconnected(problem)
    with _lock:
        if not TOKEN_FILE.exists():
            raise GmailDisconnected("Sign in to the demo Gmail account to start")
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
        except ValueError:
            raise GmailDisconnected("The saved Gmail sign-in is damaged. Connect again")
        if not creds.valid:
            try:
                creds.refresh(Request())
            except RefreshError:
                raise GmailDisconnected("The Gmail sign-in expired or was revoked. Connect again")
            except TransportError:
                raise GmailError("Can't reach Google. Retrying")
            TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        return creds


def _build(creds):
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def service():
    """A new client each time, because Google's client isn't safe to share between threads."""
    return _build(load_credentials())


def execute(request, retries=2):
    try:
        return request.execute(num_retries=retries)
    except RefreshError:
        raise GmailDisconnected("The Gmail sign-in expired or was revoked. Connect again")
    except HttpError as e:
        if e.status_code == 401:
            raise GmailDisconnected("Google rejected the Gmail sign-in. Connect again")
        raise GmailError(f"Gmail error {e.status_code}: {e.reason}")
    except (GoogleAuthError, HttpLib2Error, OSError) as e:
        raise GmailError(f"Can't reach Gmail: {e}")


def check_account(svc):
    """Refuse any account but the demo one, so the agent can't be let loose on a personal inbox."""
    address = execute(svc.users().getProfile(userId="me"))["emailAddress"].lower()
    if address != support_email():
        raise GmailDisconnected(f"Signed in as {address}, but SUPPORT_EMAIL is {support_email()}")


# --- Reading ---

def processed_label_id(svc) -> str:
    for label in execute(svc.users().labels().list(userId="me")).get("labels", []):
        if label["name"] == PROCESSED_LABEL:
            return label["id"]
    return execute(svc.users().labels().create(userId="me", body={"name": PROCESSED_LABEL}))["id"]


def is_for_agent(subject: str) -> bool:
    """True if the subject contains RefAgent anywhere, in any case, or as "ref agent" / "ref-agent"."""
    return "refagent" in re.sub(r"[\s_-]+", "", subject.lower())


def new_message_ids(svc) -> list[str]:
    """Unread inbox mail for the agent that isn't labelled yet, oldest first.

    Gmail's search only matches whole words, so the subject is checked here. For any
    other mail, the subject line is the only thing read.
    """
    found = execute(svc.users().messages().list(
        userId="me", labelIds=["INBOX", "UNREAD"], q="-label:refagent-processed", maxResults=100))
    ids = []
    for message in reversed(found.get("messages", [])):
        if message["id"] in _other_mail:
            continue
        headers = execute(svc.users().messages().get(
            userId="me", id=message["id"], format="metadata", metadataHeaders=["Subject"]))["payload"].get("headers", [])
        if is_for_agent(" ".join(h["value"] for h in headers)):
            ids.append(message["id"])
        else:
            _other_mail.add(message["id"])
    return ids


def mark_processed(svc, message_id: str, label_id: str):
    execute(svc.users().messages().modify(userId="me", id=message_id, body={"addLabelIds": [label_id]}))


def fetch(svc, message_id: str) -> dict:
    """Read one message into the columns of the emails table, plus gmail_thread_id."""
    data = execute(svc.users().messages().get(userId="me", id=message_id, format="raw"))
    raw = base64.urlsafe_b64decode(data["raw"] + "=" * (-len(data["raw"]) % 4))
    message = email.message_from_bytes(raw, policy=email.policy.default)
    name, address = parseaddr(str(message.get("From", "")))
    return {
        "gmail_message_id": data["id"],
        "gmail_thread_id": data["threadId"],
        "message_id_header": one_line(message.get("Message-ID")),
        "references_header": one_line(message.get("References")),
        "from_name": one_line(name),
        "from_email": address.lower(),
        "subject": one_line(message.get("Subject")) or "(no subject)",
        "body": strip_quotes(read_body(message))[:MAX_BODY_CHARS],
        "received_at": datetime.fromtimestamp(int(data["internalDate"]) / 1000, timezone.utc)
                               .strftime("%Y-%m-%d %H:%M:%S"),
        "skipped_reason": skip_reason(message, address.lower()),
    }


def one_line(value) -> str:
    return " ".join(str(value or "").split())


def skip_reason(message, address: str) -> str | None:
    """Mail the agent must not answer. Replying to automated mail can start an endless loop."""
    if not address:
        return "No sender address"
    if address == support_email():
        return "Sent by this account"
    if (str(message.get("Auto-Submitted", "no")).strip().lower() != "no"
            or str(message.get("Precedence", "")).strip().lower() in ("bulk", "list", "junk")
            or message.get("List-Id") or message.get("List-Unsubscribe")
            or re.match(r"(no-?reply|do-?not-?reply|mailer-daemon|postmaster)\b", address)):
        return "Automated mail"
    return None


class _TextOnly(HTMLParser):
    BREAKS = {"br", "p", "div", "tr", "li", "h1", "h2", "h3", "blockquote"}

    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head"):
            self.hidden += 1
        elif tag in self.BREAKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def read_body(message) -> str:
    part = message.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, UnicodeError):  # unknown or wrong charset
        text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    if part.get_content_type() == "text/html":
        parser = _TextOnly()
        parser.feed(text)
        text = "".join(parser.parts)
    return re.sub(r"\n{3,}", "\n\n", text.replace("\r\n", "\n")).strip()


def strip_quotes(text: str) -> str:
    """Drop the quoted copy of earlier messages; the conversation already stores them."""
    kept = re.split(r"\n+On [^\n]*(?:\n[^\n]*)?wrote:\s*\n+(?=>|$)", text + "\n", maxsplit=1)[0]
    kept = "\n".join(line for line in kept.split("\n") if not line.startswith(">")).strip()
    return kept or text


# --- Sending ---

def send_reply(incoming, thread_id: str, body: str) -> dict:
    """Reply to a stored email inside its Gmail thread. Returns Gmail's id for the reply."""
    message = EmailMessage()
    message["To"] = incoming["from_email"]
    message["From"] = support_email()
    subject = incoming["subject"]
    message["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    if incoming["message_id_header"]:
        message["In-Reply-To"] = incoming["message_id_header"]
        message["References"] = f"{incoming['references_header']} {incoming['message_id_header']}".strip()
    message.set_content(body)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    # No automatic retries: a retry after a lost response would email the customer twice.
    sent = execute(service().users().messages().send(
        userId="me", body={"raw": raw, "threadId": thread_id}), retries=0)
    return {"gmail_message_id": sent["id"], "subject": message["Subject"]}
