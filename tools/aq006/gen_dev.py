"""AQ-006 dev task generator -> tasks_dev.json (public, development split). INTERNAL evidence."""
import json, sys

COMMON = ("Build ONE self-contained file index.html (inline CSS and JS, no external resources, no libraries, "
          "no network). It must really work: implement the behaviour with JavaScript. Use the exact visible labels "
          "given below. Set <html lang>, a <title> equal to the H1 text, and exactly one <h1>. ")


def b(n, **k): return {"role": "button", "name": n, **k}
def lab(n, **k): return {"label": n, **k}
def role(r, n=None): return {"role": r, **({"name": n} if n else {})}
def C(id, dim, steps, assert_, vp=1280, settle=0): return {"id": id, "dim": dim, "vp": vp, "steps": steps, "assert": assert_, "settle": settle}


def tasks():
    out = []
    s1 = [{"fill": lab("Workspace name"), "value": "Acme"}, {"click": b("^Next$")}]
    s2 = s1 + [{"click": {"role": "radio", "name": "11-50"}}, {"click": b("^Next$")}]
    s3 = s2 + [{"click": b("^Finish$")}]
    out.append({"id": "D1", "family": "multi-step onboarding", "split": "dev", "title": "Workspace setup",
        "brief": COMMON + "H1 'Workspace setup'. A 3-step wizard showing one step at a time with progress text 'Step 1 of 3' (then 'Step 2 of 3', 'Step 3 of 3'). "
        "Step 1: text input labelled 'Workspace name' (required) and button 'Next'. Step 2: radio group with legend 'Team size' and options '1-10', '11-50', '51+' (required), buttons 'Back' and 'Next'. "
        "Step 3: checkbox 'Send me product updates' (optional), buttons 'Back' and 'Finish'. Clicking Next on step 1 with an empty name must stay on step 1, show the error 'Enter a workspace name' and move keyboard focus to the name field; "
        "Next on step 2 with no option chosen must stay on step 2 and show 'Choose a team size'. Errors must be announced to assistive technology. Pressing Enter in the name field acts as Next. Back keeps previously entered values. "
        "Finish replaces the wizard with a heading 'All set' and the lines 'Workspace: <name>' and 'Team size: <size>'. Must work at 390px and 1280px wide.",
        "required": ["Workspace setup", "Step 1 of 3", "Workspace name", "Next"], "min": {"inputs": 1},
        "checks": [
            C("start", "functional", [], [{"bodyHas": "Step 1 of 3"}, {"visible": lab("Workspace name")}]),
            C("err_stays", "error_states", [{"click": b("^Next$")}], [{"bodyHas": "Enter a workspace name"}, {"bodyHas": "Step 1 of 3"}]),
            C("err_focus", "keyboard", [{"click": b("^Next$")}], [{"focused": lab("Workspace name")}]),
            C("err_announced", "accessibility", [{"click": b("^Next$")}], [{"count": {"css": "[role=alert],[aria-live=assertive],[aria-live=polite],[role=status]"}, "min": 1}]),
            C("step2", "interaction", s1, [{"bodyHas": "Step 2 of 3"}, {"visible": {"role": "radio", "name": "11-50"}}]),
            C("err2", "error_states", s1 + [{"click": b("^Next$")}], [{"bodyHas": "Choose a team size"}, {"bodyHas": "Step 2 of 3"}]),
            C("back_keeps", "interaction", s1 + [{"click": b("^Back$")}], [{"value": lab("Workspace name"), "is": "^Acme$"}]),
            C("finish", "functional", s3, [{"bodyHas": "All set"}, {"bodyHas": "Workspace: Acme"}, {"bodyHas": "Team size: 11-50"}]),
            C("enter_next", "keyboard", [{"fill": lab("Workspace name"), "value": "Acme"}, {"press": "Enter"}], [{"bodyHas": "Step 2 of 3"}]),
            C("mobile_flow", "responsive", s3, [{"bodyHas": "All set"}, {"noHScroll": True}], vp=390),
        ]})
    names_all = ["Aero Lamp", "Beam Desk", "Cove Chair", "Dusk Lamp", "Echo Speaker", "Flux Headset", "Grid Shelf", "Halo Light"]
    out.append({"id": "D2", "family": "filter and sort list", "split": "dev", "title": "Catalog",
        "brief": COMMON + "H1 'Catalog'. Show these 8 products as a list, each with name, category and price: Aero Lamp (Lighting, $45), Beam Desk (Furniture, $320), Cove Chair (Furniture, $180), Dusk Lamp (Lighting, $60), "
        "Echo Speaker (Audio, $130), Flux Headset (Audio, $90), Grid Shelf (Furniture, $75), Halo Light (Lighting, $30). Default order: name A-Z. Controls: text input labelled 'Search products' (filters by name as you type), "
        "select labelled 'Category' (All, Lighting, Furniture, Audio), select labelled 'Sort by' (Name A-Z, Price low to high, Price high to low). A result count line reads '8 products' (or '1 product' for exactly one) and updates politely for screen readers. "
        "When nothing matches show 'No products match your filters' and a button 'Clear filters' that resets all controls. Must work at 390px and 1280px wide without horizontal page scroll.",
        "required": ["Catalog", "Search products", "Category", "Sort by", "Aero Lamp", "Halo Light", "$320"], "min": {"inputs": 3},
        "checks": [
            C("initial", "functional", [], [{"bodyHas": "8 products"}, {"order": names_all}]),
            C("search", "interaction", [{"fill": lab("Search products"), "value": "lamp"}], [{"bodyHas": "2 products"}, {"bodyNot": "Beam Desk"}]),
            C("category", "interaction", [{"select": lab("Category"), "value": "Audio"}], [{"bodyHas": "2 products"}, {"bodyNot": "Aero Lamp"}]),
            C("sort_asc", "functional", [{"select": lab("Sort by"), "value": "Price low to high"}], [{"order": ["Halo Light", "Aero Lamp", "Dusk Lamp", "Grid Shelf", "Flux Headset", "Echo Speaker", "Cove Chair", "Beam Desk"]}]),
            C("sort_desc", "functional", [{"select": lab("Sort by"), "value": "Price high to low"}], [{"order": ["Beam Desk", "Cove Chair", "Echo Speaker", "Flux Headset", "Grid Shelf", "Dusk Lamp", "Aero Lamp", "Halo Light"]}]),
            C("combo", "interaction", [{"select": lab("Category"), "value": "Furniture"}, {"select": lab("Sort by"), "value": "Price low to high"}], [{"order": ["Grid Shelf", "Cove Chair", "Beam Desk"]}, {"bodyNot": "Aero Lamp"}]),
            C("empty", "error_states", [{"fill": lab("Search products"), "value": "zzz"}], [{"bodyHas": "No products match your filters"}, {"visible": b("Clear filters")}]),
            C("clear", "interaction", [{"fill": lab("Search products"), "value": "zzz"}, {"click": b("Clear filters")}], [{"bodyHas": "8 products"}, {"value": lab("Search products"), "is": "^$"}]),
            C("singular", "text", [{"fill": lab("Search products"), "value": "halo"}], [{"bodyHas": "1 product"}, {"bodyNot": "1 products"}]),
            C("live_region", "accessibility", [], [{"count": {"css": "[aria-live],[role=status]"}, "min": 1}]),
            C("mobile", "responsive", [{"fill": lab("Search products"), "value": "lamp"}], [{"bodyHas": "2 products"}, {"noHScroll": True}], vp=390),
        ]})
    ed = [{"click": b("Edit profile")}]
    out.append({"id": "D3", "family": "editable profile", "split": "dev", "title": "Your profile",
        "brief": COMMON + "H1 'Your profile'. Read-only view shows Name 'Jordan Lee', Email 'jordan@example.com', Bio 'Designer from Lisbon.' and a button 'Edit profile'. Edit profile switches to edit mode with text inputs labelled 'Name', 'Email', and a textarea labelled 'Bio' "
        "(max 160 characters, with a live counter reading like '21/160'), prefilled with the current values, and buttons 'Save changes' and 'Cancel'. Save with an empty name shows 'Name is required'; with an invalid email shows 'Enter a valid email address'; "
        "the page stays in edit mode, errors are announced to assistive technology, and focus moves to the first invalid field. A valid Save updates the read-only view and shows a status message 'Profile saved' (role status). Cancel discards edits. "
        "Escape cancels edit mode. After Save or Cancel keyboard focus returns to the 'Edit profile' button. Must work at 390px and 1280px wide.",
        "required": ["Your profile", "Jordan Lee", "jordan@example.com", "Designer from Lisbon.", "Edit profile"], "min": {},
        "checks": [
            C("view", "functional", [], [{"bodyHas": "Jordan Lee"}, {"bodyHas": "jordan@example.com"}]),
            C("edit_prefill", "functional", ed, [{"value": lab("^Name"), "is": "^Jordan Lee$"}, {"value": lab("^Email"), "is": "jordan@example"}]),
            C("save", "interaction", ed + [{"fill": lab("^Name"), "value": "Sam Rivera"}, {"click": b("Save changes")}], [{"bodyHas": "Sam Rivera"}, {"bodyHas": "Profile saved"}, {"hidden": b("Save changes")}]),
            C("cancel", "interaction", ed + [{"fill": lab("^Name"), "value": "Zed Zed"}, {"click": b("^Cancel$")}], [{"bodyNot": "Zed Zed"}, {"bodyHas": "Jordan Lee"}]),
            C("err_name", "error_states", ed + [{"fill": lab("^Name"), "value": ""}, {"click": b("Save changes")}], [{"bodyHas": "Name is required"}, {"visible": b("Save changes")}]),
            C("err_focus", "keyboard", ed + [{"fill": lab("^Name"), "value": ""}, {"click": b("Save changes")}], [{"focused": lab("^Name")}]),
            C("err_email", "error_states", ed + [{"fill": lab("^Email"), "value": "nope"}, {"click": b("Save changes")}], [{"bodyHas": "Enter a valid email address"}, {"focused": lab("^Email")}]),
            C("focus_return", "keyboard", ed + [{"click": b("^Cancel$")}], [{"focused": b("Edit profile")}]),
            C("escape", "keyboard", ed + [{"press": "Escape"}], [{"hidden": b("Save changes")}]),
            C("counter", "functional", ed + [{"fill": lab("^Bio"), "value": "hello"}], [{"bodyHas": "5/160"}]),
            C("status_role", "accessibility", ed + [{"click": b("Save changes")}], [{"count": {"css": "[role=status],[aria-live]"}, "min": 1}]),
            C("mobile", "responsive", ed + [{"fill": lab("^Name"), "value": "Sam Rivera"}, {"click": b("Save changes")}], [{"bodyHas": "Sam Rivera"}, {"noHScroll": True}], vp=390),
        ]})
    op = [{"click": b("Delete account")}]
    out.append({"id": "D4", "family": "accessible modal dialog", "split": "dev", "title": "Account settings",
        "brief": COMMON + "H1 'Account settings'. A short settings page with a button 'Delete account'. Activating it opens a modal dialog (role dialog, aria-modal true, named 'Delete account?' via aria-labelledby) containing the text 'This cannot be undone.', "
        "a text input labelled 'Type DELETE to confirm', and buttons 'Cancel' and 'Delete'. 'Delete' is disabled until the input equals DELETE exactly. When the dialog opens, focus moves to the input; Tab and Shift+Tab stay inside the dialog; "
        "Escape, Cancel, or a click on the backdrop closes it and returns focus to the 'Delete account' button; the page behind must not be reachable while open. 'Delete' closes the dialog and shows the status text 'Account deleted'. Must work at 390px and 1280px wide.",
        "required": ["Account settings", "Delete account"], "min": {},
        "checks": [
            C("open", "functional", op, [{"visible": {"role": "dialog", "name": "Delete account\\?"}}, {"bodyHas": "This cannot be undone"}]),
            C("modal_attr", "accessibility", op, [{"attr": role("dialog"), "name": "aria-modal", "value": "true"}]),
            C("focus_in", "keyboard", op, [{"focused": lab("Type DELETE")}]),
            C("esc", "keyboard", op + [{"press": "Escape"}], [{"hidden": role("dialog")}, {"focused": b("Delete account")}]),
            C("cancel", "interaction", op + [{"click": b("^Cancel$")}], [{"hidden": role("dialog")}, {"focused": b("Delete account")}]),
            C("gate", "interaction", op, [{"disabled": b("^Delete$")}]),
            C("gate_open", "interaction", op + [{"fill": lab("Type DELETE"), "value": "DELETE"}], [{"enabled": b("^Delete$")}]),
            C("confirm", "functional", op + [{"fill": lab("Type DELETE"), "value": "DELETE"}, {"click": b("^Delete$")}], [{"hidden": role("dialog")}, {"bodyHas": "Account deleted"}]),
            C("trap_tab", "keyboard", op + [{"tab": 5}], [{"inside": role("dialog")}]),
            C("trap_shift", "keyboard", op + [{"press": "Shift+Tab"}, {"press": "Shift+Tab"}, {"press": "Shift+Tab"}], [{"inside": role("dialog")}]),
            C("backdrop", "interaction", op + [{"clickAt": [4, 4]}], [{"hidden": role("dialog")}]),
            C("mobile", "responsive", op, [{"visible": role("dialog")}, {"noHScroll": True}], vp=390),
        ]})
    return out


if __name__ == "__main__":
    json.dump({"version": "aq006-dev/1", "note": "dev split, public. Not used for acceptance.", "heldout_gates": ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8"], "tasks": tasks()}, open(sys.argv[1], "w"), indent=1, sort_keys=True)
