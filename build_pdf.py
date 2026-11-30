#!/usr/bin/env python3
"""
CV PDF Builder — reads cv_data.json and renders a styled A4 PDF.
Run: python3 build_pdf.py [--data path/to/cv_data.json]
Photo: place photo.png next to this script to include it automatically.
"""

import json, os, sys, argparse

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer,
    HRFlowable, Table, TableStyle, KeepTogether,
)
from reportlab.platypus.flowables import Flowable

# ── PALETTE ───────────────────────────────────────────────────
NAVY  = colors.HexColor('#1E3A6E')
TEXT  = colors.HexColor('#1A1A1A')
GRAY  = colors.HexColor('#555555')
LGRAY = colors.HexColor('#8A9AB0')
RULE  = colors.HexColor('#DDE3EC')

W, H    = A4          # 595pt × 841pt
PHOTO_R = 38          # photo circle radius in points (diameter = 68pt ≈ 24mm)
SECTION_TEXT_X = 10
ENTRY_TITLE_X = 16
SECTION_SUB_INDENT = 12

S = {}


# ── STYLES ────────────────────────────────────────────────────

def _init_styles(has_photo):
    # When a photo is present we add rightIndent to header styles
    # so the text doesn't flow behind the photo circle.
    ri = (PHOTO_R * 2 + 12) if has_photo else 0
    S.update({
        'name': ParagraphStyle('name',
            fontName='Helvetica-Bold', fontSize=22,
            textColor=TEXT, leading=26, spaceAfter=3, rightIndent=ri),

        'role_title': ParagraphStyle('role_title',
            fontName='Helvetica', fontSize=11,
            textColor=NAVY, leading=15, spaceAfter=7, rightIndent=ri),

        'contact': ParagraphStyle('contact',
            fontName='Helvetica', fontSize=8,
            textColor=GRAY, leading=13, rightIndent=ri),

        'profile': ParagraphStyle('profile',
            fontName='Helvetica', fontSize=9,
            textColor=GRAY, leading=13, spaceAfter=2,
            leftIndent=SECTION_TEXT_X),

        'entry_left': ParagraphStyle('entry_left',
            fontName='Helvetica', fontSize=9,
            textColor=TEXT, leading=12),

        'period': ParagraphStyle('period',
            fontName='Helvetica', fontSize=7.5,
            textColor=LGRAY, leading=12,
            alignment=2),   # 2 = right-align

        'bullet': ParagraphStyle('bullet',
            fontName='Helvetica', fontSize=8.5,
            textColor=GRAY, leading=13,
            leftIndent=SECTION_TEXT_X + SECTION_SUB_INDENT, spaceAfter=1),

        'stack': ParagraphStyle('stack',
            fontName='Helvetica-Oblique', fontSize=7.5,
            textColor=NAVY, leading=10,
            leftIndent=SECTION_TEXT_X + SECTION_SUB_INDENT, spaceAfter=8),

        'edu_sub': ParagraphStyle('edu_sub',
            fontName='Helvetica', fontSize=8.5,
            textColor=GRAY, leading=12,
            leftIndent=SECTION_TEXT_X + SECTION_SUB_INDENT),

        'edu_detail': ParagraphStyle('edu_detail',
            fontName='Helvetica', fontSize=8,
            textColor=GRAY, leading=12,
            leftIndent=SECTION_TEXT_X + SECTION_SUB_INDENT, spaceAfter=8),

        'skill_line': ParagraphStyle('skill_line',
            fontName='Helvetica', fontSize=8,
            textColor=GRAY, leading=13, spaceAfter=3,
            leftIndent=SECTION_TEXT_X),
    })


# ── CUSTOM FLOWABLE ───────────────────────────────────────────

class SectionHeader(Flowable):
    def __init__(self, title, available_width):
        Flowable.__init__(self)
        self.title  = title.upper()
        self.width  = available_width
        self.height = 16

    def draw(self):
        c = self.canv
        c.setFillColor(NAVY)
        c.rect(0, 1, 3, 11, fill=1, stroke=0)
        c.setFont('Helvetica-Bold', 8.5)
        c.setFillColor(TEXT)
        c.drawString(SECTION_TEXT_X, 3, self.title)
        c.setStrokeColor(RULE)
        c.setLineWidth(0.5)
        c.line(0, -2, self.width, -2)


# ── HELPERS ───────────────────────────────────────────────────

def esc(text):
    return str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def normalize_bullet_lines(lines):
    """
    Collapse hard-wrapped text fragments into logical bullet points.
    A bullet is considered complete once the current fragment ends with
    sentence-ending punctuation.
    """
    bullets = []
    buf = []

    for line in lines:
        text = str(line).strip()
        if not text:
            continue

        buf.append(text)
        if text.endswith(('.', '!', '?')):
            bullets.append(' '.join(buf))
            buf = []

    if buf:
        bullets.append(' '.join(buf))

    return bullets


def entry_row(left_markup, period_text, doc_width):
    """
    Two-column row: content left (70%), date right-aligned (30%).
    First-column padding uses a small optical offset so larger titles
    sit directly under the section label.
    """
    left  = Paragraph(left_markup, S['entry_left'])
    right = Paragraph(esc(period_text), S['period'])
    t = Table(
        [[left, right]],
        colWidths=[doc_width * 0.70, doc_width * 0.30],
    )
    t.setStyle(TableStyle([
        ('VALIGN',        (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING',   (0, 0), (0, 0), ENTRY_TITLE_X),
        ('LEFTPADDING',   (1, 0), (1, 0), 0),
        ('RIGHTPADDING',  (0, 0), (-1, -1), 0),
        ('TOPPADDING',    (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    return t


def page_chrome(canvas, _, footer_text, photo_path=None):
    """Decorative strips, footer, and optional circular photo — drawn on every page."""
    canvas.saveState()

    canvas.setFillColor(NAVY)
    canvas.rect(0, H - 5, W, 5, fill=1, stroke=0)   # top strip
    canvas.rect(0, 0, W, 5, fill=1, stroke=0)        # bottom strip

    canvas.setFont('Helvetica', 7)
    canvas.setFillColor(LGRAY)
    canvas.drawCentredString(W / 2, 10, footer_text)

    if photo_path and os.path.exists(photo_path):
        cx = W - 18 * mm - PHOTO_R
        cy = H - 18 * mm - PHOTO_R
        # Clip to a circle before drawing the image
        p = canvas.beginPath()
        p.circle(cx, cy, PHOTO_R)
        canvas.clipPath(p, stroke=0, fill=0)
        canvas.drawImage(
            ImageReader(photo_path),
            cx - PHOTO_R, cy - PHOTO_R, PHOTO_R * 2, PHOTO_R * 2,
            preserveAspectRatio=True,
        )

    canvas.restoreState()


# ── SECTION BUILDERS ──────────────────────────────────────────

def _profile_section(data, dw, story):
    story.append(SectionHeader('Profile', dw))
    story.append(Spacer(1, 4))

    lines = data['profile'] if isinstance(data['profile'], list) \
            else data['profile'].split('\n')
    buf = []
    for line in lines:
        if line.strip():
            buf.append(line.strip())
        elif buf:
            story.append(Paragraph(esc(' '.join(buf)), S['profile']))
            buf = []
    if buf:
        story.append(Paragraph(esc(' '.join(buf)), S['profile']))
    story.append(Spacer(1, 4))


def _experience_section(data, dw, story):
    story.append(Spacer(1, 10))
    story.append(SectionHeader('Experience', dw))
    story.append(Spacer(1, 4))

    for exp in data['experience']:
        markup = (f"<b>{esc(exp['role'])}</b>  "
                  f"<font color='#1E3A6E'>{esc(exp['company'])}</font>")
        block = [entry_row(markup, exp['period'], dw), Spacer(1, 3)]
        for line in normalize_bullet_lines(exp.get('lines', [])):
            block.append(Paragraph(esc(line), S['bullet']))
        if exp.get('stack'):
            block.append(Paragraph(esc(exp['stack']), S['stack']))
        block.append(Spacer(1, 2))
        story.append(KeepTogether(block))


def _projects_section(data, dw, story):
    story.append(Spacer(1, 10))
    story.append(SectionHeader('Projects', dw))
    story.append(Spacer(1, 4))

    for proj in data['projects']:
        block = [entry_row(f"<b>{esc(proj['name'])}</b>", proj['period'], dw),
                 Spacer(1, 3)]
        for line in normalize_bullet_lines(proj.get('lines', [])):
            block.append(Paragraph(esc(line), S['bullet']))
        if proj.get('stack'):
            block.append(Paragraph(esc(proj['stack']), S['stack']))
        story.append(KeepTogether(block))


def _education_section(data, dw, story):
    story.append(Spacer(1, 10))
    story.append(SectionHeader('Education', dw))
    story.append(Spacer(1, 4))

    edu = data['education']
    block = [
        entry_row(f"<b>{esc(edu['school'])}</b>", edu['period'], dw),
        Paragraph(esc(edu['degree']), S['edu_sub']),
        Paragraph(esc(edu['details']), S['edu_detail']),
    ]
    story.append(KeepTogether(block))


# ── MAIN BUILD ────────────────────────────────────────────────

def build_pdf(data, script_dir):
    photo_path = os.path.join(script_dir, 'photo.png')
    has_photo  = os.path.exists(photo_path)

    _init_styles(has_photo)

    output = data['meta'].get('output_filename', 'applications/cv_output.pdf')
    if not os.path.isabs(output):
        output = os.path.join(script_dir, output)
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)

    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=18 * mm,  bottomMargin=20 * mm,
    )

    dw = doc.width
    h  = data['header']
    footer_text = (f"{h['name']}  ·  {h['location']}  ·  "
                   f"{h['email']}  ·  {h['linkedin']}")

    story = []

    # ── HEADER ────────────────────────────────────────────────
    story.append(Paragraph(esc(h['name']), S['name']))
    story.append(Paragraph(esc(h['role']), S['role_title']))
    story.append(Paragraph(
        f"{esc(h['email'])}  ·  {esc(h['phone'])}  ·  {esc(h['location'])}",
        S['contact']))
    story.append(Paragraph(
        f"{esc(h['linkedin'])}  ·  {esc(h['github'])}",
        S['contact']))
    story.append(Spacer(1, 6))
    story.append(HRFlowable(width='100%', thickness=0.8, color=LGRAY, spaceAfter=8))

    # ── SECTIONS ──────────────────────────────────────────────
    _profile_section(data, dw, story)
    _experience_section(data, dw, story)
    _projects_section(data, dw, story)
    _education_section(data, dw, story)

    # Skills + Languages kept together so they never split across pages
    skills_text  = ' · '.join(data['skills']['technical'])
    skills_block = [
        Spacer(1, 10),
        SectionHeader('Skills & Languages', dw),
        Spacer(1, 4),
        Paragraph(f"<b>Technical:</b>  {esc(skills_text)}", S['skill_line']),
        Paragraph(f"<b>Languages:</b>  {esc(data['skills']['languages'])}", S['skill_line']),
    ]
    story.append(KeepTogether(skills_block))

    # ── RENDER ────────────────────────────────────────────────
    doc.build(
        story,
        onFirstPage=lambda c, d: page_chrome(c, d, footer_text, photo_path if has_photo else None),
        onLaterPages=lambda c, d: page_chrome(c, d, footer_text),
    )

    print(f"✓ PDF saved: {output}")
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Render cv_data.json → PDF')
    parser.add_argument('--data', default='cv_data.json',
                        help='Path to cv_data.json (default: cv_data.json)')
    args = parser.parse_args()

    script_dir = os.path.dirname(os.path.abspath(__file__))
    data_path  = args.data if os.path.isabs(args.data) \
                 else os.path.join(script_dir, args.data)

    if not os.path.exists(data_path):
        print(f"Error: {data_path} not found")
        sys.exit(1)

    with open(data_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    build_pdf(data, script_dir)
