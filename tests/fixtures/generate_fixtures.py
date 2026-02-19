#!/usr/bin/env python3
"""Generate deterministic PDF and DOCX test fixtures.

Run this script to (re)generate:
  - sample_resume.pdf  (2-page PDF with headers, bullets, metrics)
  - sample_cover.docx  (3-paragraph cover letter with boilerplate + bullets)

Dependencies: reportlab, python-docx (both in pyproject.toml [dev])
"""

from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parent


def generate_pdf() -> None:
    """Generate a 2-page sample resume PDF using reportlab."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
    )

    output_path = FIXTURE_DIR / "sample_resume.pdf"
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
    )

    styles = getSampleStyleSheet()
    heading = styles["Heading1"]
    subheading = styles["Heading2"]
    body = styles["BodyText"]
    bullet_style = ParagraphStyle(
        "Bullet",
        parent=body,
        leftIndent=20,
        bulletIndent=10,
        spaceBefore=4,
        spaceAfter=4,
    )

    story = []

    # Page 1 content
    story.append(Paragraph("Jane Doe", heading))
    story.append(Paragraph("Senior Software Engineer", subheading))
    story.append(Spacer(1, 12))
    story.append(Paragraph(
        "Experienced engineer with 8+ years building distributed systems "
        "and leading high-performing teams.",
        body,
    ))
    story.append(Spacer(1, 12))

    story.append(Paragraph("Professional Experience", subheading))
    story.append(Spacer(1, 6))

    story.append(Paragraph("Acme Corp — Senior Software Engineer (2021–Present)", body))
    bullets_page1 = [
        "Led migration of 3 microservices to Kubernetes, reducing deploy time by 40%",
        "Designed event-driven architecture handling 50K events per second",
        "Mentored 4 junior engineers through structured onboarding program",
        "Implemented automated testing pipeline achieving 95% code coverage",
        "Reduced infrastructure costs by $120K annually through resource optimization",
    ]
    for b in bullets_page1:
        story.append(Paragraph(f"• {b}", bullet_style))
    story.append(Spacer(1, 8))

    story.append(Paragraph("Widgets Inc — Software Engineer (2018–2021)", body))
    bullets_widget = [
        "Built real-time analytics pipeline processing 10M records per day",
        "Increased throughput by 40% via horizontal scaling and caching improvements",
        "Implemented OAuth 2.0 authentication serving 200K monthly active users",
        "Reduced API latency by 60% through caching layer optimization",
    ]
    for b in bullets_widget:
        story.append(Paragraph(f"• {b}", bullet_style))
    story.append(Spacer(1, 8))

    story.append(Paragraph("StartupCo — Junior Developer (2016–2018)", body))
    bullets_startup = [
        "Developed customer-facing dashboard used by 5K daily active users",
        "Wrote comprehensive API documentation reducing onboarding time by 30%",
        "Contributed to open-source monitoring tool with 2K GitHub stars",
    ]
    for b in bullets_startup:
        story.append(Paragraph(f"• {b}", bullet_style))
    story.append(Spacer(1, 12))

    # Page 2 content (enough to force page break)
    story.append(Paragraph("Education", subheading))
    story.append(Paragraph("B.S. Computer Science — Stanford University, 2016", body))
    story.append(Spacer(1, 12))

    story.append(Paragraph("Technical Skills", subheading))
    skills = [
        "Languages: Python, Go, Java, TypeScript, Rust",
        "Frameworks: FastAPI, Django, React, gRPC, GraphQL",
        "Infrastructure: Kubernetes, Docker, Terraform, AWS, GCP",
        "Databases: PostgreSQL, Redis, DynamoDB, Elasticsearch",
        "Practices: CI/CD, TDD, Event Sourcing, Domain-Driven Design",
    ]
    for s in skills:
        story.append(Paragraph(f"• {s}", bullet_style))
    story.append(Spacer(1, 12))

    story.append(Paragraph("Certifications", subheading))
    certs = [
        "AWS Solutions Architect – Professional (2023)",
        "Certified Kubernetes Administrator – CKA (2022)",
        "Google Cloud Professional Data Engineer (2021)",
    ]
    for c in certs:
        story.append(Paragraph(f"• {c}", bullet_style))
    story.append(Spacer(1, 12))

    story.append(Paragraph("Publications & Talks", subheading))
    story.append(Paragraph(
        "\"Scaling Event-Driven Systems at Acme\" — presented at KubeCon 2023",
        body,
    ))
    story.append(Paragraph(
        "\"Practical Caching Strategies for High-Traffic APIs\" — blog post, 2022",
        body,
    ))
    story.append(Spacer(1, 12))

    story.append(Paragraph("Professional Achievements", subheading))
    achievements = [
        "Promoted to Senior Engineer after 18 months (fastest in department history)",
        "Received company-wide Innovation Award for event-driven architecture redesign",
        "Led cross-team initiative to standardize API design patterns across 8 services",
        "Achieved 99.99% uptime SLA on production payment processing system",
    ]
    for a in achievements:
        story.append(Paragraph(f"• {a}", bullet_style))

    doc.build(story)
    print(f"Generated: {output_path}")


def generate_docx() -> None:
    """Generate a sample cover letter DOCX with boilerplate text."""
    import docx

    output_path = FIXTURE_DIR / "sample_cover.docx"
    doc = docx.Document()

    doc.add_paragraph(
        "I am writing to express my interest in the position "
        "of Senior Software Engineer at Acme Corp. With over eight years "
        "of experience in distributed systems and backend engineering, "
        "I am confident in my ability to contribute meaningfully to your team."
    )

    doc.add_paragraph(
        "In my current role, I have led the migration of critical services "
        "to Kubernetes, designed event-driven architectures handling high "
        "throughput, and mentored junior engineers. Key accomplishments include:"
    )

    # Bullet list paragraph
    bullet_items = [
        "Reduced deployment time by 40% through container orchestration",
        "Designed systems processing 50K events per second",
        "Mentored 4 engineers through structured onboarding",
    ]
    for item in bullet_items:
        p = doc.add_paragraph(item, style="List Bullet")
        # Ensure the paragraph is non-empty
        assert p.text == item

    doc.add_paragraph(
        "I am writing to express my interest in the position "
        "and would welcome the opportunity to discuss how my background "
        "aligns with your team's goals. Thank you for your consideration."
    )

    doc.save(str(output_path))
    print(f"Generated: {output_path}")


if __name__ == "__main__":
    generate_pdf()
    generate_docx()
    print("All fixtures generated successfully.")
