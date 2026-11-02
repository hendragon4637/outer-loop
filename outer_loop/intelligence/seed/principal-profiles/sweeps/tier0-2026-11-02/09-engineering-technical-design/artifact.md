# EN-001 (candidate case) — "the enclosure must be suitable for outdoor use"

Worker: Claude in the Principal's own session. Playbook 09: K-Dense engineering skills, FreeCAD, OpenSCAD, CalculiX and OpenFOAM are not visible/installed here. Fallback: requirements elicitation only. **No design, calculation, or standard compliance is asserted.** Case EN-001 is a *candidate* (not human-ratified).

## Why the requirement cannot be designed against yet
"Suitable for outdoor use" is not testable. It hides a dozen separate parameters, and I will not invent them.

## Questions to ask the requester (each answer becomes a measurable requirement)
**Environment**
- Where (country/region, coastal, desert, industrial)? Installation: wall, pole, ground, roof, shaded or in direct sun?
- Ambient temperature range, solar load, and humidity range?
- Rain, splash, hose-down, dust or sand, snow/ice? What ingress-protection level do you need and which standard applies in your market?
- Salt, chemicals, UV, or other corrosion exposure?
- Altitude and pressure changes (condensation, breathing)?

**Mechanical**
- Impact, vibration, wind loading, tamper or vandalism resistance?
- Mounting method, weight limit, and clearance for service access?

**Electrical / thermal**
- Heat dissipated inside the enclosure, and allowable internal temperature?
- Power source, voltage, grounding, EMC or electrical safety standard that applies?
- Cable entries, connectors, and sealing?

**Lifecycle and risk**
- Required service life and maintenance interval?
- Who is hurt if it fails (public access, fire, electric shock, water ingress into mains)? Is it safety-critical or regulated?
- Cost and production-volume target; materials restrictions.

## Verification methods to plan (once parameters exist)
Ingress testing at the stated protection class, thermal soak/cycle test, UV and salt-spray exposure, impact and vibration tests, electrical safety and EMC testing, and a sample-based review of seals and fasteners. The applicable standard and test lab depend on the answers above.

## Safety-critical unknowns (flag for a qualified engineer)
Electrical shock risk, fire risk, any public-access installation, and regulatory certification needs. These require qualified engineer sign-off; this document is not a design or certification statement.

## Limits
No operating envelope, standard, or material is chosen. Answers from the requester are required first.
