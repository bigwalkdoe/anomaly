from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from anomaly_core.models.compliance import ComplianceFramework, Control, FindingControlMapping
from anomaly_core.models.finding import Finding

# Curated default frameworks. Each entry maps a code/title/category to a list of control codes.
_DEFAULT_FRAMEWORKS: list[dict[str, Any]] = [
    {
        "code": "nist_csf",
        "name": "NIST Cybersecurity Framework",
        "version": "2.0",
        "description": "US National Institute of Standards and Technology Cybersecurity Framework.",
        "categories": {
            "GOVERN": ["GV.OC-01", "GV.RM-01", "GV.OV-01", "GV.RR-01"],
            "IDENTIFY": ["ID.AM-01", "ID.RA-01", "ID.IM-01"],
            "PROTECT": ["PR.AA-01", "PR.AT-01", "PR.DS-01", "PR.PS-01"],
            "DETECT": ["DE.CM-01", "DE.AE-01"],
            "RESPOND": ["RS.MA-01", "RS.AN-01", "RS.CO-01"],
            "RECOVER": ["RC.RP-01", "RC.CO-01"],
        },
    },
    {
        "code": "cis_controls",
        "name": "CIS Critical Security Controls",
        "version": "8",
        "description": "Center for Internet Security Critical Security Controls v8.",
        "categories": {
            "GOVERNANCE": ["1.1", "1.2", "2.1"],
            "PROTECTION": ["4.1", "4.2", "3.1", "5.1", "6.1"],
            "DETECTION": ["7.1", "8.1"],
            "RESPONSE": ["9.1", "10.1", "17.1"],
            "RECOVERY": ["11.1", "12.1"],
        },
    },
    {
        "code": "owasp_top10",
        "name": "OWASP Top 10",
        "version": "2021",
        "description": "OWASP Top 10 application security risks (2021).",
        "categories": {
            "INJECTION": ["A03:2021-Injection"],
            "AUTH": [
                "A01:2021-Broken Access Control",
                "A07:2021-Identification and Authentication Failures",
            ],
            "CONFIG": ["A05:2021-Security Misconfiguration"],
            "CRYPTO": ["A02:2021-Cryptographic Failures"],
            "OTHER": [
                "A04:2021-Insecure Design",
                "A06:2021-Vulnerable and Outdated Components",
                "A08:2021-Software and Data Integrity Failures",
                "A09:2021-Security Logging and Monitoring Failures",
                "A10:2021-Server-Side Request Forgery (SSRF)",
            ],
        },
    },
]


async def seed_default_frameworks(db: AsyncSession, organization_id: uuid.UUID | None) -> int:
    """Idempotently seed the default frameworks and controls for an organization."""
    created = 0
    for fw in _DEFAULT_FRAMEWORKS:
        existing = await db.scalar(
            select(ComplianceFramework).where(
                ComplianceFramework.code == fw["code"],
                ComplianceFramework.organization_id == organization_id,
            )
        )
        if existing is not None:
            continue
        framework = ComplianceFramework(
            organization_id=organization_id,
            name=fw["name"],
            code=fw["code"],
            version=fw.get("version"),
            description=fw.get("description"),
        )
        db.add(framework)
        await db.flush()
        for category, codes in fw["categories"].items():
            for code in codes:
                db.add(
                    Control(
                        framework_id=framework.id,
                        code=code,
                        title=code,
                        category=category,
                    )
                )
        created += 1
    if created:
        await db.commit()
    return created


async def compliance_for_engagement(
    db: AsyncSession,
    engagement_id: uuid.UUID,
    framework_id: uuid.UUID,
) -> dict[str, Any]:
    """Compute compliance coverage and gap analysis for an engagement/framework."""
    framework = await db.get(ComplianceFramework, framework_id)
    if framework is None:
        return {"error": "Framework not found"}

    controls = (await db.scalars(select(Control).where(Control.framework_id == framework_id))).all()
    control_ids = [c.id for c in controls]
    if not control_ids:
        return {
            "framework_id": str(framework_id),
            "framework": framework.name,
            "total_controls": 0,
            "covered_controls": 0,
            "coverage": 0.0,
            "gaps": [],
        }

    findings = (
        await db.scalars(select(Finding).where(Finding.engagement_id == engagement_id))
    ).all()
    finding_ids = [f.id for f in findings]

    mappings = (
        await db.scalars(
            select(FindingControlMapping).where(FindingControlMapping.control_id.in_(control_ids))
        )
    ).all()
    if finding_ids:
        mappings = [m for m in mappings if m.finding_id in finding_ids]
    mapped_control_ids = {m.control_id for m in mappings}
    gaps = [
        {
            "control_id": str(c.id),
            "code": c.code,
            "title": c.title,
            "category": c.category,
        }
        for c in controls
        if c.id not in mapped_control_ids
    ]
    covered = len(control_ids) - len(gaps)
    return {
        "framework_id": str(framework_id),
        "framework": framework.name,
        "version": framework.version,
        "total_controls": len(control_ids),
        "covered_controls": covered,
        "coverage": round(covered / len(control_ids), 4) if control_ids else 0.0,
        "open_findings": len(findings),
        "gaps": gaps,
    }
