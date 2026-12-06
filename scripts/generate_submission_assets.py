"""Generate lightweight, dependency-minimal submission diagrams and PDFs."""

from __future__ import annotations

import json
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
MINT, SAGE, EMERALD, PAPER, INK, WHITE = "#E6F5EF", "#B8E0D2", "#287D68", "#F7FAF8", "#203B35", "#FFFFFF"


def architecture_svg() -> str:
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1400" height="900" viewBox="0 0 1400 900">
<rect width="1400" height="900" fill="{PAPER}"/><style>text{{font-family:Arial,sans-serif;fill:{INK}}}.title{{font-size:28px;font-weight:700}}.label{{font-size:18px;font-weight:700}}.small{{font-size:15px}}.box{{stroke:{SAGE};stroke-width:2;rx:16}}.arrow{{stroke:{EMERALD};stroke-width:3;fill:none;marker-end:url(#m)}}</style>
<defs><marker id="m" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L10,3 L0,6 Z" fill="{EMERALD}"/></marker></defs>
<text x="60" y="58" class="title">Sahulat AI Concierge — actual runtime architecture</text>
<rect x="55" y="105" width="210" height="120" fill="{WHITE}" class="box"/><text x="160" y="150" text-anchor="middle" class="label">Customer</text><text x="160" y="180" text-anchor="middle" class="small">Web browser / ID session</text>
<rect x="330" y="85" width="310" height="160" fill="{MINT}" class="box"/><text x="485" y="130" text-anchor="middle" class="label">Streamlit frontend</text><text x="485" y="162" text-anchor="middle" class="small">streamlit_app.py</text><text x="485" y="188" text-anchor="middle" class="small">Home · Services · Booking · Chat</text><text x="485" y="214" text-anchor="middle" class="small">Session state + UX routing</text>
<path d="M265 165 H330" class="arrow"/>
<rect x="710" y="60" width="300" height="105" fill="{WHITE}" class="box"/><text x="860" y="102" text-anchor="middle" class="label">Google Gemini</text><text x="860" y="130" text-anchor="middle" class="small">Intent + tool selection</text>
<rect x="710" y="205" width="300" height="105" fill="{MINT}" class="box"/><text x="860" y="247" text-anchor="middle" class="label">LangGraph workflow</text><text x="860" y="275" text-anchor="middle" class="small">classify → specialist → tools</text>
<path d="M640 135 H710" class="arrow"/><path d="M860 165 V205" class="arrow"/><path d="M640 205 H710" class="arrow"/>
<rect x="1080" y="85" width="260" height="220" fill="{WHITE}" class="box"/><text x="1210" y="125" text-anchor="middle" class="label">Orchestrator</text><text x="1210" y="160" text-anchor="middle" class="small">Home Services Agent</text><text x="1210" y="192" text-anchor="middle" class="small">Health Appointments Agent</text><text x="1210" y="224" text-anchor="middle" class="small">Policy &amp; Support Agent</text><text x="1210" y="266" text-anchor="middle" class="small">Allow-listed tools</text>
<path d="M1010 260 H1080" class="arrow"/>
<rect x="360" y="380" width="330" height="155" fill="{WHITE}" class="box"/><text x="525" y="425" text-anchor="middle" class="label">Deterministic tools</text><text x="525" y="457" text-anchor="middle" class="small">Provider search · availability</text><text x="525" y="485" text-anchor="middle" class="small">Policy retrieval · booking</text><text x="525" y="513" text-anchor="middle" class="small">Cancellation · simulated payment</text>
<rect x="770" y="380" width="330" height="155" fill="{MINT}" class="box"/><text x="935" y="425" text-anchor="middle" class="label">Guardrails</text><text x="935" y="457" text-anchor="middle" class="small">Explicit confirmation</text><text x="935" y="485" text-anchor="middle" class="small">Ownership + quote + spend limits</text><text x="935" y="513" text-anchor="middle" class="small">Safety / privacy refusal</text>
<path d="M1210 305 V345 H525 V380" class="arrow"/><path d="M1210 305 V345 H935 V380" class="arrow"/>
<rect x="160" y="650" width="300" height="130" fill="{WHITE}" class="box"/><text x="310" y="695" text-anchor="middle" class="label">CSV data pack</text><text x="310" y="728" text-anchor="middle" class="small">customers · services · providers</text><text x="310" y="754" text-anchor="middle" class="small">availability · FAQ · bookings</text>
<rect x="550" y="650" width="300" height="130" fill="{WHITE}" class="box"/><text x="700" y="695" text-anchor="middle" class="label">SQLite persistence</text><text x="700" y="728" text-anchor="middle" class="small">app customers · bookings</text><text x="700" y="754" text-anchor="middle" class="small">payments · pending actions</text>
<rect x="940" y="650" width="300" height="130" fill="{WHITE}" class="box"/><text x="1090" y="695" text-anchor="middle" class="label">Execution tracing</text><text x="1090" y="728" text-anchor="middle" class="small">sanitized JSONL events</text><text x="1090" y="754" text-anchor="middle" class="small">agent activity panel</text>
<path d="M525 535 V610 H310 V650" class="arrow"/><path d="M935 535 V610 H700 V650" class="arrow"/><path d="M935 535 V610 H1090 V650" class="arrow"/>
</svg>'''


def architecture_png(path: Path) -> None:
    width, height = 1400, 900
    image = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 20)
        bold = ImageFont.truetype("DejaVuSans-Bold.ttf", 24)
        title = ImageFont.truetype("DejaVuSans-Bold.ttf", 30)
    except OSError:
        font = bold = title = ImageFont.load_default()
    draw.text((55, 35), "Sahulat AI Concierge — actual runtime architecture", fill=INK, font=title)
    boxes = [(55,105,265,225,"Customer","Web browser / ID session",WHITE),(330,85,640,245,"Streamlit frontend","streamlit_app.py\nHome · Services · Booking · Chat\nSession state + UX routing",MINT),(710,60,1010,165,"Google Gemini","Intent + tool selection",WHITE),(710,205,1010,310,"LangGraph workflow","classify → specialist → tools",MINT),(1080,85,1340,305,"Orchestrator","Home Services Agent\nHealth Appointments Agent\nPolicy & Support Agent\nAllow-listed tools",WHITE),(360,380,690,535,"Deterministic tools","Provider search · availability\nPolicy retrieval · booking\nCancellation · simulated payment",WHITE),(770,380,1100,535,"Guardrails","Explicit confirmation\nOwnership + quote + spend limits\nSafety / privacy refusal",MINT),(160,650,460,780,"CSV data pack","customers · services · providers\navailability · FAQ · bookings",WHITE),(550,650,850,780,"SQLite persistence","app customers · bookings\npayments · pending actions",WHITE),(940,650,1240,780,"Execution tracing","sanitized JSONL events\nagent activity panel",WHITE)]
    for x1,y1,x2,y2,head,body,color in boxes:
        draw.rounded_rectangle((x1,y1,x2,y2), radius=16, fill=color, outline=SAGE, width=3)
        draw.text(((x1+x2)//2, y1+18), head, fill=INK, font=bold, anchor="ma")
        draw.multiline_text(((x1+x2)//2, y1+55), body, fill=INK, font=font, anchor="ma", align="center", spacing=6)
    def arrow(a,b): draw.line((a[0],a[1],b[0],b[1]), fill=EMERALD, width=4)
    arrow((265,165),(330,165)); arrow((640,135),(710,135)); arrow((860,165),(860,205)); arrow((640,205),(710,255)); arrow((1010,260),(1080,260)); arrow((1210,305),(1210,345)); arrow((1210,345),(525,345)); arrow((525,345),(525,380)); arrow((935,345),(935,380)); arrow((525,535),(525,610)); arrow((525,610),(310,610)); arrow((310,610),(310,650)); arrow((935,535),(935,610)); arrow((935,610),(700,610)); arrow((700,610),(700,650)); arrow((1090,610),(1090,650))
    image.save(path)


def pdf_page(path: Path, title: str, subtitle: str, sections: list[tuple[str, str]]) -> None:
    # Minimal one-page PDF writer using built-in Helvetica; no extra dependency.
    width, height = 595, 842
    commands = ["q", "0.902 0.961 0.937 rg", "0 0 595 842 re f", "Q", "q", "0.157 0.490 0.408 rg", "40 785 515 22 re f", "Q"]
    def esc(text: str) -> str: return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    def text(x: int, y: int, value: str, size: int, color: str = "0.125 0.231 0.208"):
        commands.extend(["BT", f"{color} rg", f"/F1 {size} Tf", f"{x} {y} Td", f"({esc(value)}) Tj", "ET"])
    text(48, 753, title, 22, "1 1 1"); text(48, 728, subtitle, 10, "0.25 0.38 0.34")
    y = 690
    for heading, body in sections:
        text(48, y, heading, 13, "0.157 0.490 0.408"); y -= 18
        for line in textwrap.wrap(body, width=86):
            text(52, y, line, 9); y -= 13
        y -= 10
        if y < 55: break
    stream = "\n".join(commands).encode("latin-1", "replace")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"]
    data = bytearray(b"%PDF-1.4\n"); offsets = [0]
    for index, obj in enumerate(objects, 1): offsets.append(len(data)); data.extend(f"{index} 0 obj\n".encode()); data.extend(obj); data.extend(b"\nendobj\n")
    xref = len(data); data.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode()); data.extend(b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:])); data.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(data)


def main() -> None:
    (ROOT / "docs/diagrams").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs/reports").mkdir(parents=True, exist_ok=True)
    svg = architecture_svg(); (ROOT / "docs/diagrams/ARCHITECTURE.svg").write_text(svg, encoding="utf-8"); architecture_png(ROOT / "docs/diagrams/ARCHITECTURE.png")
    results = json.loads((ROOT / "evaluation/results.json").read_text(encoding="utf-8"))
    pdf_page(ROOT / "docs/reports/SYNOPSIS.pdf", "Sahulat AI Concierge", "FemHack 2026 · one-page project synopsis", [("Participants", "Participant name and institution: [ADD BEFORE SUBMISSION]."), ("Problem", "Customers need one trustworthy place to discover local home and health services, understand policies, and complete guarded bookings."), ("Solution and objectives", "A Streamlit concierge combines Gemini and LangGraph with specialist agents, data-backed provider tools, conversation context, and deterministic safety boundaries."), ("Architecture and stack", "Streamlit, Python, Pandas, Google Gemini via LangChain, LangGraph, SQLite, CSV datasets, and sanitized JSONL tracing. Specialists cover Home Services, Health Appointments, and Policy & Support."), ("Implemented features", "Registration and customer access, service/provider search, real availability, booking and cancellation, simulated payments, FAQ retrieval, session memory, confirmation prompts, ownership checks, and spending limits."), ("Evaluation", f"Deterministic isolated evaluation: {results['passed']}/{results['total']} scenarios passed ({results['pass_rate']*100:.0f}%). Live Gemini execution is a separately gated dependency and was not claimed in this local run."), ("Conclusion", "Sahulat demonstrates a practical, explainable, and guarded multi-agent service experience. Production authentication, deployment hardening, and live-model monitoring remain future work.")])
    pdf_page(ROOT / "docs/reports/EVALUATION_REPORT.pdf", "Sahulat Evaluation Report", f"Deterministic submission suite · {results['passed']}/{results['total']} passed", [(f"{s['id']} · {'PASS' if s['passed'] else 'FAIL'} · {s['category']}", f"Agent: {s['agent_selected'] or 'none'} | Tools: {', '.join(s['tools_invoked']) or 'none'} | {s['actual']}") for s in results["scenarios"]])


if __name__ == "__main__": main()
