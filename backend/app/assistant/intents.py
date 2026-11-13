"""The questions the assistant can answer.

Each intent has example questions (English and Hinglish, with placeholders
for names / months / numbers) and keywords. A new way of asking is taught by
adding one more example line here.

keywords: phrase -> weight (0..1). A phrase counts when all its words appear.
needs: slots the answer can't do without ("customer", "person", "invoice");
       they're filled from the conversation when the question doesn't say.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Intent:
    name: str
    title: str  # shown on "did you mean" buttons
    examples: list[str]
    keywords: dict[str, float]
    needs: list[str] = field(default_factory=list)
    button_text: str = ""  # what a button for this intent sends


INTENTS: list[Intent] = [
    Intent(
        "overdue_invoices", "Overdue invoices",
        [
            "overdue invoices", "show overdue invoices", "which invoices are overdue", "overdue invoices dikhao",
            "kaunse bill late hai", "kiska payment due nikal gaya", "late payments", "past due invoices",
            "<customer> ki overdue invoices", "which clients have not paid on time", "kaunse invoice ka due date nikal gaya",
            "kis kis ka paisa late hai", "overdue list", "jo invoice late chal rahi hai", "<customer> ka kaunsa bill late hai",
        ],
        {"overdue": 1.0, "late": 0.8, "due nikal": 0.9, "past due": 0.9, "time pe nahi": 0.6, "delay": 0.5,
         "not pay on time": 0.9, "not paid on time": 0.9, "date nikal": 0.9, "paisa nahi aaya": 0.7},
        button_text="Overdue invoices",
    ),
    Intent(
        "approval_pending", "Invoices to approve",
        [
            "invoices waiting for approval", "approval pending invoices", "kaunsi invoice approve karni hai",
            "ai ne kaunsi invoices banayi", "invoices made by ai", "to approve list", "what do i need to approve",
            "approve karne ke liye kya pending hai", "ai invoices dikhao", "nayi ai invoices", "awaiting approval",
            "kitni invoice approve karni baaki hai", "review karne wali invoices",
        ],
        {"approve": 1.0, "approval": 1.0, "to approve": 1.0, "ai ne": 0.7, "made by ai": 0.8, "ai invoice": 0.8,
         "review": 0.4, "awaiting": 0.7},
        button_text="Invoices to approve",
    ),
    Intent(
        "invoice_list", "Invoices list",
        [
            "show invoices", "invoice list", "<customer> ki invoices", "<customer> ke bills dikhao", "draft invoices",
            "paid invoices", "sent invoices", "<month> ki invoices", "<customer> ki <month> ki invoices",
            "unpaid invoices", "all invoices", "kitni invoices bani <month>", "list of bills for <customer>",
            "<person> ki invoices", "cancelled invoices", "void invoices", "voided invoices", "partially paid invoices", "kaunsi invoices paid hai",
            "kaunse bills abhi tak paid nahi hue", "open invoices", "invoices of <customer>",
            "restored invoices", "how many are restore", "kaunsi invoices restore hui", "archive se wapas aayi invoices",
            "how many invoices in draft",
        ],
        {"invoice": 0.45, "bill": 0.4, "list": 0.3, "draft": 0.5, "paid": 0.4, "sent": 0.4, "unpaid": 0.5,
         "cancelled": 0.5, "void": 0.5, "voided": 0.5, "restore": 0.5},
        button_text="All invoices",
    ),
    Intent(
        "archived_invoices", "Archive",
        [
            "archived invoices", "archive mein kya hai", "deleted invoices", "rejected invoices", "show archive",
            "jo invoices delete ki thi", "reject ki hui invoices kahan hai", "archive list", "deleted bills",
            "kaunsi invoices archive mein hai",
        ],
        {"archive": 1.0, "deleted": 0.8, "delete ki": 0.8, "reject": 0.6, "rejected": 0.8, "hata": 0.4},
        button_text="Archive",
    ),
    Intent(
        "invoice_detail", "Invoice details",
        [
            "<invoice>", "show <invoice>", "<invoice> dikhao", "<invoice> details", "<invoice> ka status",
            "<invoice> kab due hai", "<invoice> ka amount", "<invoice> ka po kya hai", "what is in <invoice>",
            "<invoice> paid hai kya", "<invoice> me kitna baaki hai", "<invoice> ki details batao", "is invoice ka status",
            "ye invoice kab due hai", "uska due date", "uska status kya hai",
        ],
        {"<invoice>": 1.0, "details": 0.4, "status": 0.3, "due date": 0.3, "kab due": 0.4},
        needs=["invoice"],
    ),
    Intent(
        "invoice_sources", "Where an invoice came from",
        [
            "<invoice> kis timesheet se bani", "<invoice> was made from which documents", "<invoice> ka source",
            "which documents were used for <invoice>", "<invoice> me ai ki warning kya hai", "<invoice> kaise bani",
            "ye invoice kahan se bani", "is invoice ke documents", "source documents of <invoice>",
        ],
        {"source": 0.8, "kis timesheet se": 1.0, "made from": 0.9, "kahan se bani": 1.0, "kaise bani": 0.8,
         "kis document": 1.0, "se bana": 0.8, "se bani": 0.8, "based on": 0.6,
         "documents": 0.3, "warning": 0.7},
        needs=["invoice"],
    ),
    Intent(
        "timesheets_received", "Timesheets received",
        [
            "timesheets received", "kiski timesheet aayi", "<month> ki timesheets", "show timesheets",
            "which timesheets came in", "<customer> ki timesheets", "<person> ki timesheet", "timesheet list",
            "kaunsi timesheets aa gayi", "timesheets that came <period>", "kitni timesheets aayi <month>",
            "received timesheets for <month>",
        ],
        {"timesheet": 0.45, "aayi": 0.5, "aa gayi": 0.5, "aa chuki": 0.6, "received": 0.6, "came": 0.4, "mili": 0.4},
        button_text="Timesheets received",
    ),
    Intent(
        "timesheets_missing", "Missing timesheets",
        [
            "missing timesheets", "kiski timesheet nahi aayi", "who has not sent timesheet", "timesheet abhi tak nahi aayi",
            "<month> ki missing timesheets", "kis consultant ki timesheet baaki hai", "pending timesheets",
            "which consultants have not submitted timesheets", "timesheet kaun bhejna bhool gaya",
            "<customer> ki kaunsi timesheet nahi aayi",
        ],
        {"missing": 1.0, "nahi aayi": 1.0, "not sent": 0.9, "not submitted": 0.9, "baaki": 0.4, "pending": 0.4,
         "needs to send": 0.9, "still": 0.3, "not received": 0.9,
         "bhool": 0.6, "timesheet": 0.3},
        button_text="Missing timesheets",
    ),
    Intent(
        "timesheets_need_input", "Timesheets that need you",
        [
            "timesheets that need my input", "kaunsi timesheet atki hai", "stuck timesheets", "timesheet me problem",
            "which timesheets have errors", "needs input", "timesheets jinka customer nahi chuna",
            "kaunsi timesheet padhi nahi gayi", "timesheet failed", "timesheets waiting for me",
        ],
        {"atki": 1.0, "stuck": 1.0, "needs input": 1.0, "need input": 1.0, "error": 0.6, "problem": 0.6,
         "failed": 0.6, "nahi chuna": 0.6, "padhi nahi": 0.8},
        button_text="Timesheets that need you",
    ),
    Intent(
        "why_not_billed", "Why a timesheet wasn't billed",
        [
            "<person> ka bill kyun nahi bana", "why was <person> not billed", "<person> ki invoice kyun nahi bani",
            "<person> ki timesheet ka invoice nahi bana", "<person> ka invoice kahan hai", "why no invoice for <person>",
            "<customer> ki invoice kyun nahi bani", "<person> <month> ka bill bana kya", "was <person> billed for <month>",
            "<person> ki timesheet ka kya hua", "kyun nahi bana bill", "invoice kyun nahi bani",
        ],
        {"kyun nahi": 1.0, "why": 0.6, "nahi bana": 0.8, "nahi bani": 0.8, "not billed": 1.0, "bana kya": 0.7,
         "kya hua": 0.5, "billed": 0.5},
    ),
    Intent(
        "hours_worked", "Hours worked",
        [
            "<person> ne kitne ghante kaam kiya", "how many hours did <person> work", "<person> ke hours",
            "<month> ke hours", "total hours <month>", "<person> ka overtime", "kitne hours bill hue <month>",
            "hours worked by <person> in <month>", "overtime hours", "<customer> ke consultants ke hours",
        ],
        {"hours": 1.0, "ghanta": 1.0, "overtime": 0.8, "kaam kiya": 0.6, "worked": 0.7},
    ),
    Intent(
        "email_intake", "Timesheets by email",
        [
            "mail se kya aaya", "emails received", "timesheets by email", "kaunsi email file nahi li gayi",
            "mailbox connected hai kya", "email intake status", "what came by email", "mail check hua kya",
            "email se timesheet aayi kya", "files not taken from email", "inbox me kya aaya", "email settings status",
        ],
        {"email": 1.0, "mail": 0.9, "mailbox": 1.0, "inbox": 0.7, "not taken": 0.6, "nahi li": 0.6},
        button_text="Timesheets by email",
    ),
    Intent(
        "receivables", "Money to collect",
        [
            "kitna paisa aana baaki hai", "total receivable", "how much money is outstanding", "<customer> ka balance",
            "<customer> ka kitna baaki hai", "how much do customers owe", "outstanding amount", "pending amount",
            "kitna payment aana hai", "who owes me money", "<customer> se kitna lena hai", "amount due total",
        ],
        {"receivable": 1.0, "aana baaki": 1.0, "outstanding": 0.9, "owe": 0.9, "balance": 0.7, "lena hai": 0.8,
         "baaki": 0.5, "pending amount": 0.9, "aana hai": 0.7, "due amount": 0.9, "amount due": 0.9,
         "pending from": 0.8, "kitna pending": 0.8},
        button_text="Money to collect",
    ),
    Intent(
        "aging", "How old unpaid money is",
        [
            "aging report", "receivables aging", "30 din se purana kitna baaki hai", "kitna paisa 60 days se pending hai",
            "how old are unpaid invoices", "aging of <customer>", "90 days late amount", "purane pending payments",
        ],
        {"aging": 1.0, "ageing": 1.0, "purana": 0.8, "purane": 0.8, "how old": 0.9, "days late": 0.6,
         "din se zyada": 0.9, "days se zyada": 0.9, "more than days": 0.8, "older than": 0.8},
    ),
    Intent(
        "payments_received", "Payments received",
        [
            "payments received", "kitna payment aaya", "<period> kitna paisa aaya", "<customer> ne kitna pay kiya",
            "recent payments", "<month> me kitna payment mila", "who paid <period>", "payment history",
            "kis kis ne pay kiya", "money received <month>", "last payments",
        ],
        {"payment": 0.6, "paisa aaya": 1.0, "payment aaya": 1.0, "received": 0.5, "pay kiya": 0.9, "mila": 0.5,
         "paid us": 0.8, "collected": 0.8},
        button_text="Payments received",
    ),
    Intent(
        "month_summary", "Billing summary",
        [
            "<month> me kitna bill hua", "billing summary <month>", "total billing <month>", "monthly billing",
            "is mahine kitna bill kiya", "how much did we invoice <month>", "<month> ka total", "customer wise billing <month>",
            "consultant wise billing", "revenue <month>", "<customer> ka <month> ka total", "kitne ka invoice gaya <month>",
        ],
        {"kitna bill": 1.0, "billing": 0.7, "summary": 0.8, "total": 0.5, "revenue": 0.9, "invoice kiya": 0.6,
         "customer wise": 0.8, "consultant wise": 0.8, "monthly": 0.6},
        button_text="This month's billing",
    ),
    Intent(
        "consultant_rate", "Consultant rate",
        [
            "<person> ka rate kya hai", "what is <person>'s rate", "<person> ka overtime rate", "<person> ka bill rate",
            "rate of <person>", "<person> ko kitne per hour", "<person> ka po", "<person> ka contract kab tak hai",
            "rate kya hai", "hourly rate", "<person> ki rate",
        ],
        {"rate": 1.0, "per hour": 0.8, "hourly": 0.8, "bill rate": 1.0, "overtime rate": 1.0},
        needs=["person"],
    ),
    Intent(
        "customer_terms", "Customer terms",
        [
            "<customer> ke payment terms", "<customer> ka po number", "<customer> ki terms kya hai",
            "<customer> combined invoice banti hai kya", "<customer> ko invoice kahan bhejni hai", "net days for <customer>",
            "<customer> ka contract", "payment terms", "po number", "uska po", "<customer> ki billing details",
            "how should we invoice <customer>",
        ],
        {"terms": 1.0, "po": 0.8, "po number": 1.0, "net": 0.6, "combined": 0.7, "kahan bhejni": 0.7,
         "billing details": 0.7, "payment terms": 1.0},
        needs=["customer"],
    ),
    Intent(
        "contract_expiry", "Contracts ending",
        [
            "kiska contract khatam ho raha hai", "contracts expiring soon", "which contracts end this month",
            "expiring po", "kaunse contract expire hone wale hai", "<customer> ka contract kab khatam", "contract renewal",
            "assignments ending soon", "<days> me kaunse contract khatam",
        ],
        {"expire": 1.0, "expiring": 1.0, "khatam": 0.9, "ending": 0.8, "renewal": 0.8, "end date": 0.7},
        button_text="Contracts ending soon",
    ),
    Intent(
        "customer_details", "Customer details",
        [
            "customer details", "tell me about customer details", "customers list", "show my customers",
            "kitne customers hai", "who are my customers", "mere clients kaun hai", "all customers", "customer list dikhao",
            "<customer> ki details", "tell me about <customer>", "<customer> ke baare me batao", "<customer> details",
            "<customer> ka email", "<customer> ka address", "<customer> ka phone number", "<customer> ka contact",
            "<customer> ki info", "info about <customer>", "client details", "<customer> ka profile",
        ],
        {"customers": 0.9, "customer": 0.4, "clients": 0.8, "client": 0.5, "details": 0.4, "info": 0.5,
         "address": 0.8, "phone": 0.8, "contact": 0.7, "profile": 0.8, "baare": 0.6, "about": 0.4},
        button_text="Customers",
    ),
    Intent(
        "dashboard_numbers", "Business overview",
        [
            "dashboard numbers", "dashboard me kya hai", "cash flow kitna hai", "cash flow", "profit and loss",
            "profit kitna hua", "how much profit did i make", "net income", "net income this year", "kitna kamaya",
            "income and expenses", "expenses kitne hue", "kharcha kitna hua", "how is my business doing",
            "business kaisa chal raha hai", "overview of my business", "money in and money out",
            "how much do i owe", "bills i owe", "payable and owing", "is saal ka profit", "last 12 months cash flow",
            "income vs expense", "top expenses", "kis pe sabse zyada kharcha hua",
            "profit and loss for last fiscal year", "p l last 12 month", "give me profit loss", "net income this quarter",
            "<month> ka profit", "cash flow this fiscal year", "pichle saal ka profit", "expenses breakdown",
            "expense breakdown for this fiscal year", "how much do i owe vendors", "payable and owing", "<period> ka profit",
            "net income compared to last year", "how was my business <period>", "business overview <period>",
            "give me overview about business how it was during <period>", "<period> business kaisa raha",
        ],
        {"cash flow": 1.0, "cashflow": 1.0, "profit": 1.0, "loss": 0.7, "breakdown": 0.6, "p l": 0.8, "pnl": 1.0, "net income": 1.0, "income": 0.6,
         "expenses": 0.9, "expense": 0.9, "kharcha": 0.9, "kamaya": 0.9, "dashboard": 0.9, "overview": 0.7,
         "payable": 0.9, "owe": 0.4, "i owe": 1.0, "do i owe": 1.0, "owing": 0.8, "business kaisa": 0.9},
        button_text="Business Overview",
    ),
    Intent(
        "ai_billing_status", "AI billing status",
        [
            "ai billing status", "ai billing on hai kya", "is ai billing on", "ai billing chal raha hai kya",
            "last ai run", "ai ne last time kya banaya", "when did ai billing last run", "ai billing kab chala",
            "what did ai billing do", "ai run status", "auto billing status", "is ai billing running",
            "ai billing ka status batao", "ai ne kitni invoices banayi", "last run me kya hua", "ai billing off hai kya",
        ],
        {"ai billing": 1.0, "ai": 0.5, "auto billing": 0.9, "last run": 0.9, "run": 0.4, "chala": 0.5,
         "status": 0.3, "running": 0.5, "banayi": 0.4},
        button_text="AI Billing Status",
    ),
    Intent(
        "invoice_pdf", "Invoice PDF",
        [
            "<invoice> ki pdf", "pdf of <invoice>", "<invoice> pdf", "download <invoice>", "<invoice> download karo",
            "<invoice> ki pdf do", "<invoice> pdf bhejo", "give me the pdf of <invoice>", "invoice pdf",
            "pdf link", "<invoice> ka pdf link", "print <invoice>", "pdf chahiye",
        ],
        {"pdf": 1.0, "download": 0.8, "print": 0.6, "<invoice>": 0.3},
        needs=["invoice"],
        button_text="Invoice PDF",
    ),
    Intent(
        "document_detail", "What a document says",
        [
            "<document>", "explain <document>", "explain me what is there in <document>", "what is in <document>",
            "<document> mein kya hai", "<document> me kya likha hai", "<document> ki details", "<document> explain karo",
            "tell me about <document>", "<document> kya kehta hai", "summary of <document>", "<document> ka summary",
            "<document> samjhao", "open <document>", "details of <document>",
        ],
        {"<document>": 1.0, "explain": 0.4, "summary": 0.4, "samjhao": 0.4, "details": 0.3},
        needs=["document"],
    ),
    Intent(
        "documents", "Documents",
        [
            "which documents are there", "tell me which documents are present", "kaunse documents hai",
            "kaunse documents upload hue hai", "show my documents", "documents dikhao", "uploaded files",
            "<customer> ke documents", "<customer> ke kaunse documents hai", "documents of <customer>",
            "kaunse po upload hue hai", "which pos do we have", "msa aur sow kaunse hai", "contract documents dikhao",
            "<customer> ka po upload hua kya", "recent uploads", "abhi kya upload hua", "files list",
            "kitne documents hai", "how many documents", "which contracts do we have", "documents list",
        ],
        {"documents": 0.8, "document": 0.7, "upload": 0.6, "uploaded": 0.7, "files": 0.6, "file": 0.4,
         "msa": 0.6, "sow": 0.6, "po": 0.4, "pos": 0.5, "contracts": 0.4},
        button_text="Documents",
    ),
    Intent(
        "small_talk", "Hello",
        ["hi", "hello", "hey", "thanks", "thank you", "good morning", "tum kya kar sakte ho", "what can you do",
         "help me", "who are you", "ok", "shukriya", "namaste"],
        {"hi": 0.6, "hello": 1.0, "hey": 0.6, "thanks": 1.0, "thank": 1.0, "shukriya": 1.0, "namaste": 1.0,
         "what can you do": 1.0, "kya kar sakte": 1.0},
    ),
]

BY_NAME = {i.name: i for i in INTENTS}

# Main menu (shown on "New chat" and when nothing matched).
MENU = ["overdue_invoices", "approval_pending", "month_summary", "timesheets_missing", "receivables", "email_intake"]

# Words that mean the user wants something DONE (Phase 3, not yet).
ACTION_WORDS = [  # matched on the question with "<invoice>" written as "invoiceref"
    r"\bapprove (karo|kar do|kardo|it|this|invoiceref)\b", r"\bapprove\b.*\b(karo|kar do|kardo)\b", r"\breject (karo|kar do|it)\b",
    r"\b(send|bhejo|bhej do)\b.*\b(reminder|invoice|invoiceref|it|email|mail)\b", r"\binvoiceref\b.*\b(bhejo|bhej do|send kar(o|do)?)\b",
    r"\bemail karo\b", r"\bdelete (karo|kar do|it)\b", r"\b(delete|hata)\b.*\b(karo|kar do|kardo|do)\b", r"\binvoiceref\b.*\b(delete|hata do)\b", r"\b(record|add) (a )?payment\b",
    r"\bmark (as )?(paid|sent)\b", r"\bmark\b.*\bas (paid|sent)\b", r"\b(create|banao|bana do) (an? )?(invoice|bill)\b",
    r"\breminder (bhejo|send)\b", r"\brestore (karo|kar do|it)\b",
    # changing an invoice's status by hand ("mark INV-0001 as cancelled", "status change karo")
    r"\bmark\b.*\b(as )?(cancel|cancelled|canceled|void|draft|unpaid|overdue|viewed)\b",
    r"\b(cancel|void) (karo|kar do|kardo|it|invoiceref)\b", r"\binvoiceref\b.*\b(cancel|void) (karo|kar do|kardo)\b",
    r"\bstatus\b.*\b(change|badlo|badal do|update|set) (karo|kar do|kardo|to|as)\b",
    r"\b(change|update|set) (the )?status\b",
]

# Something about the app at all? (else: out of scope)
DOMAIN_WORDS = {
    "invoice", "bill", "billing", "timesheet", "payment", "paisa", "customer", "client", "consultant", "rate", "po",
    "contract", "msa", "sow", "email", "mail", "archive", "draft", "overdue", "paid", "amount", "hours", "ghanta",
    "approve", "reject", "restore", "estimate", "report", "dashboard", "logo", "business", "settings", "upload",
    "document", "ai", "<customer>", "<person>", "<invoice>", "<month>", "<document>", "app", "password", "login",
    "pdf", "profit", "income", "expenses", "kharcha", "cash",
}
