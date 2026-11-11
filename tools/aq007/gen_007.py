"""AQ-007 task generator. Emits sealed task specs (briefs + checks). INTERNAL evidence.
Splits: dev1 (V1-V3), sel1 (S1-S3), accA (A1-A4), sel2 (S4-S6), accB (B1-B4). Primary dims: functional, interaction, error_states."""
import json, sys
COMMON = ("Build ONE self-contained file index.html (inline CSS and JS, no external resources, no libraries, no network). "
          "It must really work: implement the behaviour with JavaScript. Use the exact visible labels and texts given below. "
          "Set <html lang>, a <title> equal to the H1 text, and exactly one <h1>. Must work at 390px and 1280px wide without horizontal page scroll. ")
def b(n, **k): return {"role": "button", "name": n, **k}
def lab(n, **k): return {"label": n, **k}
def role(r, n=None): return {"role": r, **({"name": n} if n else {})}
def C(id, dim, steps, assert_, vp=1280, settle=0): return {"id": id, "dim": dim, "vp": vp, "steps": steps, "assert": assert_, "settle": settle}
def T(id, family, split, title, brief, required, checks, mn=None):
    return {"id": id, "family": family, "split": split, "title": title, "brief": COMMON + brief, "required": required, "min": mn or {}, "checks": checks}
F = lambda l, v: {"fill": lab(l), "value": v}
ALERT = {"css": "[role=alert],[aria-live=assertive],[aria-live=polite],[role=status]"}

def dev1():
    o = []
    sub = [F("Email address", "a@b.co"), {"click": b("^Subscribe$")}]
    fail = [F("Email address", "fail@x.co"), {"click": b("^Subscribe$")}]
    o.append(T("V1", "async submit with retry", "dev1", "Stay in the loop",
      "H1 'Stay in the loop'. Text input labelled 'Email address', select labelled 'Frequency' (Daily, Weekly, Monthly; default Weekly), button 'Subscribe'. "
      "Subscribe with an empty or invalid email shows 'Enter a valid email address', moves focus to the email field, announces the error to assistive technology, and does not submit. "
      "A valid submit shows text 'Subscribing' and disables the Subscribe button for about 800 ms, then replaces the form with 'Subscribed: <email> (<frequency>)'. "
      "Exception: if the email contains the text 'fail', the FIRST attempt in a page load ends with the message 'Could not subscribe. Try again.' (announced, form values kept) and a button 'Try again'; activating 'Try again' repeats the submit and succeeds.",
      ["Stay in the loop", "Email address", "Subscribe", "Frequency"],
      [C("start", "functional", [], [{"visible": lab("Email address")}, {"visible": b("^Subscribe$")}]),
       C("invalid", "error_states", [{"click": b("^Subscribe$")}], [{"bodyHas": "Enter a valid email address"}]),
       C("invalid_focus", "keyboard", [F("Email address", "nope"), {"click": b("^Subscribe$")}], [{"focused": lab("Email address")}]),
       C("invalid_alert", "accessibility", [{"click": b("^Subscribe$")}], [{"count": ALERT, "min": 1}]),
       C("loading", "interaction", sub, [{"bodyHas": "Subscribing"}]),
       C("success", "functional", sub, [{"bodyHas": "Subscribed: a@b.co \\(Weekly\\)"}], settle=1200),
       C("freq", "functional", [{"select": lab("Frequency"), "value": "Monthly"}] + sub, [{"bodyHas": "\\(Monthly\\)"}], settle=1200),
       C("fail", "error_states", fail, [{"bodyHas": "Could not subscribe. Try again."}, {"visible": b("Try again")}], settle=1200),
       C("retry", "error_states", fail + [{"wait": 1200}, {"click": b("Try again")}], [{"bodyHas": "Subscribed: fail@x.co"}], settle=1200),
       C("mobile", "responsive", sub, [{"bodyHas": "Subscribed"}, {"noHScroll": True}], vp=390, settle=1200)]))
    ad = lambda n: [F("New item", n), {"click": b("^Add$")}]
    o.append(T("V2", "list with undo and persistence", "dev1", "Shopping list",
      "H1 'Shopping list'. List initially containing Milk, Eggs, Bread (in that order). Each item has a checkbox labelled with the item name and a button 'Remove <name>' (e.g. 'Remove Milk'). Text input labelled 'New item' and button 'Add' (Enter in the input also adds; the input is cleared and keeps focus after adding; new items go to the end). "
      "Adding empty/blank text shows 'Enter an item name'; adding a name that already exists (case-insensitive) shows 'Already on the list'. A summary line reads 'N items left' counting unchecked items ('1 item left' for exactly one, 'All done' when none are left) and updates politely for screen readers. "
      "Remove deletes the item and shows a status message 'Removed <name>' with a button 'Undo' that restores the item at its original position. The list, checked states and order persist in localStorage across page reloads.",
      ["Shopping list", "New item", "Milk", "Eggs", "Bread"],
      [C("initial", "functional", [], [{"order": ["Milk", "Eggs", "Bread"]}, {"bodyHas": "3 items left"}]),
       C("add", "interaction", ad("Rice"), [{"order": ["Bread", "Rice"]}, {"bodyHas": "4 items left"}]),
       C("empty", "error_states", [{"click": b("^Add$")}], [{"bodyHas": "Enter an item name"}]),
       C("dup", "error_states", ad("milk"), [{"bodyHas": "Already on the list"}, {"bodyNot": "4 items left"}]),
       C("check", "interaction", [{"check": lab("^Eggs$")}], [{"bodyHas": "2 items left"}]),
       C("singular", "text", [{"check": lab("^Eggs$")}, {"check": lab("^Milk$")}], [{"bodyHas": "1 item left"}, {"bodyNot": "1 items left"}]),
       C("all_done", "text", [{"check": lab("^Eggs$")}, {"check": lab("^Milk$")}, {"check": lab("^Bread$")}], [{"bodyHas": "All done"}]),
       C("remove", "interaction", [{"click": b("Remove Eggs")}], [{"bodyHas": "Removed Eggs"}, {"bodyNot": "3 items left"}, {"visible": b("^Undo$")}]),
       C("undo_pos", "functional", [{"click": b("Remove Eggs")}, {"click": b("^Undo$")}], [{"order": ["Milk", "Eggs", "Bread"]}, {"bodyHas": "3 items left"}]),
       C("persist", "functional", ad("Rice") + [{"check": lab("^Milk$")}, {"reload": True}], [{"order": ["Milk", "Eggs", "Bread", "Rice"]}, {"bodyHas": "3 items left"}]),
       C("live", "accessibility", [], [{"count": {"css": "[aria-live],[role=status]"}, "min": 1}]),
       C("mobile", "responsive", ad("Rice"), [{"bodyHas": "Rice"}, {"noHScroll": True}], vp=390)]))
    tabs = lambda n: role("tab", n)
    o.append(T("V3", "tabs with arrow-key navigation", "dev1", "Help center",
      "H1 'Help center'. An ARIA tabs widget: a tablist labelled 'Topics' with tabs 'Billing', 'Security', 'Shipping' (Billing selected initially) and a tabpanel for each showing exactly the text 'Billing panel content', 'Security panel content', 'Shipping panel content'. Only the selected panel is visible. "
      "Selected tab has aria-selected=true and tabindex 0; the other tabs have aria-selected=false and tabindex -1 (roving tabindex). Click selects. With focus on a tab: ArrowRight/ArrowLeft move focus to the next/previous tab AND select it, wrapping around at the ends; Home and End jump to first/last tab and select it. Each tabpanel is labelled by its tab.",
      ["Help center", "Billing", "Security", "Shipping"],
      [C("initial", "functional", [], [{"bodyHas": "Billing panel content"}, {"bodyNot": "Security panel content"}, {"attr": tabs("Billing"), "name": "aria-selected", "value": "true"}]),
       C("click", "interaction", [{"click": tabs("Security")}], [{"bodyHas": "Security panel content"}, {"bodyNot": "Billing panel content"}]),
       C("right", "interaction", [{"click": tabs("Billing")}, {"press": "ArrowRight"}], [{"focused": tabs("Security")}, {"bodyHas": "Security panel content"}]),
       C("wrap_right", "interaction", [{"click": tabs("Shipping")}, {"press": "ArrowRight"}], [{"focused": tabs("Billing")}, {"bodyHas": "Billing panel content"}]),
       C("wrap_left", "interaction", [{"click": tabs("Billing")}, {"press": "ArrowLeft"}], [{"focused": tabs("Shipping")}, {"bodyHas": "Shipping panel content"}]),
       C("end", "interaction", [{"click": tabs("Billing")}, {"press": "End"}], [{"focused": tabs("Shipping")}, {"bodyHas": "Shipping panel content"}]),
       C("home", "interaction", [{"click": tabs("Shipping")}, {"press": "Home"}], [{"focused": tabs("Billing")}, {"bodyHas": "Billing panel content"}]),
       C("roving", "accessibility", [], [{"attr": tabs("Security"), "name": "tabindex", "value": "^-1$"}, {"attr": tabs("Billing"), "name": "tabindex", "value": "^0$"}]),
       C("roles", "accessibility", [], [{"visible": role("tablist", "Topics")}, {"visible": role("tabpanel")}]),
       C("mobile", "responsive", [{"click": tabs("Shipping")}], [{"bodyHas": "Shipping panel content"}, {"noHScroll": True}], vp=390)]))
    return o

def sel1():
    o = []
    dts = lambda s, e, t="Vacation": [F("Start date", s), F("End date", e), {"select": lab("Leave type"), "value": t}]
    sb = {"click": b("Submit request")}
    o.append(T("S1", "date range form", "sel1", "Time off request",
      "H1 'Time off request'. Date inputs (type=date) labelled 'Start date' and 'End date', select labelled 'Leave type' (Vacation, Sick, Personal; default Vacation), optional textarea 'Note', button 'Submit request'. "
      "As soon as both dates are valid and end >= start, a line 'Duration: N days' (inclusive of both days; 'Duration: 1 day' for one day) appears and updates live. "
      "Submit validates in this order, showing ONE message and focusing the offending field: missing start 'Choose a start date'; missing end 'Choose an end date'; end before start 'End date must be on or after start date'; Vacation longer than 10 days 'Vacation is limited to 10 days'. Errors are announced to assistive technology. "
      "A valid submit replaces the form with 'Request submitted: <type>, <start> to <end> (<N> days)' using the ISO dates (singular '(1 day)').",
      ["Time off request", "Start date", "End date", "Leave type", "Submit request"],
      [C("start", "functional", [], [{"visible": lab("Start date")}, {"bodyNot": "Duration"}]),
       C("duration", "functional", dts("2026-03-02", "2026-03-04"), [{"bodyHas": "Duration: 3 days"}]),
       C("one_day", "text", dts("2026-03-02", "2026-03-02"), [{"bodyHas": "Duration: 1 day"}, {"bodyNot": "1 days"}]),
       C("err_start", "error_states", [sb], [{"bodyHas": "Choose a start date"}, {"focused": lab("Start date")}]),
       C("err_end", "error_states", [F("Start date", "2026-03-02"), sb], [{"bodyHas": "Choose an end date"}, {"focused": lab("End date")}]),
       C("err_order", "error_states", dts("2026-03-05", "2026-03-02") + [sb], [{"bodyHas": "End date must be on or after start date"}]),
       C("err_vac", "error_states", dts("2026-03-02", "2026-03-13") + [sb], [{"bodyHas": "Vacation is limited to 10 days"}]),
       C("sick_ok", "functional", dts("2026-03-02", "2026-03-13", "Sick") + [sb], [{"bodyHas": "Request submitted: Sick, 2026-03-02 to 2026-03-13 \\(12 days\\)"}]),
       C("submit", "functional", dts("2026-03-02", "2026-03-04") + [sb], [{"bodyHas": "Request submitted: Vacation, 2026-03-02 to 2026-03-04 \\(3 days\\)"}]),
       C("alert", "accessibility", [sb], [{"count": ALERT, "min": 1}]),
       C("mobile", "responsive", dts("2026-03-02", "2026-03-04") + [sb], [{"bodyHas": "Request submitted"}, {"noHScroll": True}], vp=390)]))
    vt = lambda n: [{"click": {"role": "radio", "name": n}}, {"click": b("^Vote$")}]
    o.append(T("S2", "poll with results", "sel1", "Quick poll",
      "H1 'Quick poll'. Question 'Which language do you prefer?' with a radio group (legend is the question) 'Python', 'JavaScript', 'Go', and button 'Vote'. Existing votes: Python 4, JavaScript 2, Go 0. Voting with nothing chosen shows 'Choose an option' (announced) and stays. "
      "After a vote the form is replaced by results, one line per option in the original order in the exact format '<Option>: <n> vote(s) (<p>%)' where '1 vote' is singular and others plural 'votes', p = round half up of 100*n/total, plus 'Total votes: <total>'. The user's choice is marked with the text '(your vote)'. "
      "A button 'Change vote' removes the user's vote and returns to the form with the previous choice preselected.",
      ["Quick poll", "Which language do you prefer?", "Python", "JavaScript", "Go", "Vote"],
      [C("start", "functional", [], [{"visible": b("^Vote$")}, {"visible": {"role": "radio", "name": "^Go$"}}, {"bodyNot": "Total votes"}]),
       C("none", "error_states", [{"click": b("^Vote$")}], [{"bodyHas": "Choose an option"}, {"visible": b("^Vote$")}]),
       C("vote_go", "functional", vt("^Go$"), [{"bodyHas": "Go: 1 vote \\(14%\\)"}, {"bodyHas": "Total votes: 7"}]),
       C("percents", "functional", vt("^Go$"), [{"bodyHas": "Python: 4 votes \\(57%\\)"}, {"bodyHas": "JavaScript: 2 votes \\(29%\\)"}]),
       C("mark", "interaction", vt("^JavaScript$"), [{"bodyHas": "JavaScript: 3 votes \\(43%\\)"}, {"bodyHas": "your vote"}]),
       C("order", "functional", vt("^Go$"), [{"order": ["Python: 4", "JavaScript: 2", "Go: 1"]}]),
       C("no_form", "interaction", vt("^Go$"), [{"hidden": b("^Vote$")}]),
       C("change", "interaction", vt("^Go$") + [{"click": b("Change vote")}], [{"visible": b("^Vote$")}, {"bodyNot": "Total votes"}]),
       C("change_pre", "interaction", vt("^Go$") + [{"click": b("Change vote")}], [{"checked": {"role": "radio", "name": "^Go$"}}]),
       C("revote", "functional", vt("^Go$") + [{"click": b("Change vote")}, {"click": {"role": "radio", "name": "^Python$"}}, {"click": b("^Vote$")}], [{"bodyHas": "Python: 5 votes \\(71%\\)"}, {"bodyHas": "Go: 0 votes \\(0%\\)"}]),
       C("mobile", "responsive", vt("^Go$"), [{"bodyHas": "Total votes: 7"}, {"noHScroll": True}], vp=390)]))
    inc, dec = b("Increase servings"), b("Decrease servings")
    o.append(T("S3", "stepper with scaled values", "sel1", "Recipe scaler",
      "H1 'Recipe scaler'. Servings stepper: button 'Decrease servings', text 'Servings: 4' (default 4), button 'Increase servings'; range 1 to 12 inclusive, and a button is DISABLED at its bound. Button 'Reset to 4' restores 4. "
      "Ingredient lines (base amounts are for 4 servings) in the exact format '<Name>: <amount> <unit>' and they scale linearly: Flour 200 g, Sugar 80 g, Eggs 2 (no unit; format 'Eggs: 2'), Milk 250 ml. Amounts are shown with up to 1 decimal and no trailing zero (e.g. 'Eggs: 1.5', 'Milk: 187.5 ml', 'Flour: 300 g'). The servings text is announced politely to assistive technology.",
      ["Recipe scaler", "Servings: 4", "Flour", "Sugar", "Eggs", "Milk"],
      [C("initial", "functional", [], [{"bodyHas": "Flour: 200 g"}, {"bodyHas": "Eggs: 2"}, {"bodyHas": "Milk: 250 ml"}]),
       C("inc", "interaction", [{"click": inc}, {"click": inc}], [{"bodyHas": "Servings: 6"}, {"bodyHas": "Flour: 300 g"}, {"bodyHas": "Eggs: 3"}, {"bodyHas": "Milk: 375 ml"}]),
       C("dec_fraction", "functional", [{"click": dec}], [{"bodyHas": "Servings: 3"}, {"bodyHas": "Eggs: 1.5"}, {"bodyHas": "Milk: 187.5 ml"}, {"bodyHas": "Flour: 150 g"}]),
       C("min", "error_states", [{"click": dec}] * 3, [{"bodyHas": "Servings: 1"}, {"disabled": dec}]),
       C("min_amount", "functional", [{"click": dec}] * 3, [{"bodyHas": "Flour: 50 g"}, {"bodyHas": "Eggs: 0.5"}]),
       C("max", "error_states", [{"click": inc}] * 8, [{"bodyHas": "Servings: 12"}, {"disabled": inc}]),
       C("max_amount", "functional", [{"click": inc}] * 8, [{"bodyHas": "Flour: 600 g"}, {"bodyHas": "Eggs: 6"}]),
       C("reset", "interaction", [{"click": inc}] * 3 + [{"click": b("Reset to 4")}], [{"bodyHas": "Servings: 4"}, {"bodyHas": "Flour: 200 g"}]),
       C("enabled_mid", "interaction", [{"click": dec}], [{"enabled": inc}, {"enabled": dec}]),
       C("live", "accessibility", [], [{"count": {"css": "[aria-live],[role=status]"}, "min": 1}]),
       C("mobile", "responsive", [{"click": inc}], [{"bodyHas": "Servings: 5"}, {"noHScroll": True}], vp=390)]))
    return o

def accA():
    o = []
    nx = b("^Next$")
    s1 = [F("Full name", "Ana Gomez"), F("Address", "12 Rua Azul"), F("Postal code", "12345"), {"click": nx}]
    card = {"role": "radio", "name": "^Card$"}
    s2 = s1 + [{"click": card}, F("Card number", "4111 1111 1111 1111")]
    po = {"click": b("Place order")}
    o.append(T("A1", "multi-step form with recovery", "accA", "Checkout",
      "H1 'Checkout'. Two steps shown one at a time with progress text 'Step 1 of 2' / 'Step 2 of 2'. Step 1 'Shipping': text inputs labelled 'Full name', 'Address', 'Postal code' and button 'Next'. Next validates and shows ALL applicable messages at once: 'Enter your full name', 'Enter your address', 'Postal code must be 5 digits'; stays on step 1, announces errors, focuses the first invalid field. "
      "Step 2 'Payment': radio group (legend 'Payment method') with 'Card' and 'Invoice'; choosing Card reveals a text input labelled 'Card number' (16 digits, spaces allowed); buttons 'Back' and 'Place order'. Place order validates: 'Choose a payment method' (none chosen) or 'Card number must be 16 digits'. Back returns to step 1 with all values kept. "
      "Draft persistence: the shipping values and current step are saved in sessionStorage as the user types/advances, and restored after a page reload (card number is NOT persisted). "
      "The FIRST valid Place order in a page load fails with the announced message 'Payment service unavailable. Your details are saved.' and a button 'Retry' (form values kept, stays on step 2); Retry (or Place order again) succeeds. Success replaces the wizard with heading 'Order confirmed' and lines 'Ship to: <name>, <address>, <postal code>' and 'Card ending <last 4 digits>' (for Invoice: 'Pay by invoice').",
      ["Checkout", "Step 1 of 2", "Full name", "Address", "Postal code", "Next"],
      [C("start", "functional", [], [{"bodyHas": "Step 1 of 2"}, {"visible": lab("Full name")}]),
       C("err_all", "error_states", [{"click": nx}], [{"bodyHas": "Enter your full name"}, {"bodyHas": "Enter your address"}, {"bodyHas": "Postal code must be 5 digits"}, {"bodyHas": "Step 1 of 2"}]),
       C("err_postal", "error_states", [F("Full name", "Ana Gomez"), F("Address", "12 Rua Azul"), F("Postal code", "123"), {"click": nx}], [{"bodyHas": "Postal code must be 5 digits"}, {"bodyNot": "Enter your full name"}, {"focused": lab("Postal code")}]),
       C("err_focus", "keyboard", [{"click": nx}], [{"focused": lab("Full name")}]),
       C("step2", "interaction", s1, [{"bodyHas": "Step 2 of 2"}, {"visible": b("Place order")}]),
       C("err_method", "error_states", s1 + [po], [{"bodyHas": "Choose a payment method"}]),
       C("err_card", "error_states", s1 + [{"click": card}, F("Card number", "4111"), po], [{"bodyHas": "Card number must be 16 digits"}]),
       C("back_keeps", "interaction", s1 + [{"click": b("^Back$")}], [{"value": lab("Full name"), "is": "^Ana Gomez$"}, {"value": lab("Postal code"), "is": "^12345$"}]),
       C("persist_form", "functional", [F("Full name", "Ana Gomez"), F("Address", "12 Rua Azul"), {"reload": True}], [{"value": lab("Full name"), "is": "^Ana Gomez$"}, {"value": lab("Address"), "is": "^12 Rua Azul$"}]),
       C("persist_step", "functional", s1 + [{"reload": True}], [{"bodyHas": "Step 2 of 2"}]),
       C("pay_fail", "error_states", s2 + [po], [{"bodyHas": "Payment service unavailable. Your details are saved."}, {"visible": b("^Retry$")}, {"bodyHas": "Step 2 of 2"}]),
       C("pay_retry", "error_states", s2 + [po, {"click": b("^Retry$")}], [{"bodyHas": "Order confirmed"}]),
       C("confirmed", "functional", s2 + [po, {"click": b("^Retry$")}], [{"bodyHas": "Ship to: Ana Gomez, 12 Rua Azul, 12345"}, {"bodyHas": "Card ending 1111"}, {"bodyNot": "4111 1111"}]),
       C("invoice", "functional", s1 + [{"click": {"role": "radio", "name": "Invoice"}}, po, {"click": b("^Retry$")}], [{"bodyHas": "Pay by invoice"}]),
       C("mobile", "responsive", s2 + [po, {"click": b("^Retry$")}], [{"bodyHas": "Order confirmed"}, {"noHScroll": True}], vp=390)]))
    names = ["AI Summit", "Art Expo", "Code Camp", "Film Night", "Food Fair", "Jazz Night", "Rock Fest", "Wine Walk"]
    ty = lambda n: {"check": lab("^\\s*" + n + "\\s*$")}
    o.append(T("A2", "filters with persisted state", "accA", "Event finder",
      "H1 'Event finder'. Show these 8 events sorted by name A-Z, each with name, type and city: AI Summit (Tech, Lisbon), Art Expo (Art, Lisbon), Code Camp (Tech, Porto), Film Night (Art, Porto), Food Fair (Food, Lisbon), Jazz Night (Music, Lisbon), Rock Fest (Music, Porto), Wine Walk (Food, Porto). "
      "Controls: a fieldset with legend 'Type' holding checkboxes 'Music', 'Tech', 'Food', 'Art' (none checked = all types; several checked = any of them); select labelled 'City' (All cities, Lisbon, Porto); text input labelled 'Search events' (name contains, case-insensitive); button 'Reset filters'. All filters combine (AND across controls). "
      "A count line reads 'N events' ('1 event' for exactly one) and updates politely for screen readers. When nothing matches show 'No events match your filters'. The filter state (checkboxes, city, search text) is saved in sessionStorage on every change and restored on page reload; Reset filters also clears the saved state.",
      ["Event finder", "Search events", "City", "Reset filters"] + names[:3],
      [C("initial", "functional", [], [{"bodyHas": "8 events"}, {"order": names}]),
       C("type", "interaction", [ty("Music")], [{"bodyHas": "2 events"}, {"order": ["Jazz Night", "Rock Fest"]}, {"bodyNot": "Code Camp"}]),
       C("multi_type", "interaction", [ty("Music"), ty("Tech")], [{"bodyHas": "4 events"}, {"bodyNot": "Wine Walk"}]),
       C("city", "interaction", [{"select": lab("City"), "value": "Lisbon"}], [{"bodyHas": "4 events"}, {"bodyNot": "Rock Fest"}]),
       C("combo", "functional", [ty("Music"), {"select": lab("City"), "value": "Porto"}], [{"bodyHas": "1 event"}, {"bodyNot": "1 events"}, {"bodyHas": "Rock Fest"}, {"bodyNot": "Jazz Night"}]),
       C("search", "interaction", [F("Search events", "NIGHT")], [{"bodyHas": "2 events"}, {"order": ["Film Night", "Jazz Night"]}]),
       C("empty", "error_states", [F("Search events", "zzz")], [{"bodyHas": "No events match your filters"}, {"bodyHas": "0 events"}]),
       C("persist", "functional", [ty("Tech"), {"select": lab("City"), "value": "Lisbon"}, {"reload": True}], [{"bodyHas": "1 event"}, {"bodyHas": "AI Summit"}, {"bodyNot": "Code Camp"}, {"checked": lab("^\\s*Tech\\s*$")}]),
       C("persist_search", "functional", [F("Search events", "fest"), {"reload": True}], [{"bodyHas": "1 event"}, {"value": lab("Search events"), "is": "^fest$"}]),
       C("reset", "interaction", [ty("Music"), F("Search events", "x"), {"click": b("Reset filters")}], [{"bodyHas": "8 events"}, {"value": lab("Search events"), "is": "^$"}]),
       C("reset_persist", "functional", [ty("Music"), {"click": b("Reset filters")}, {"reload": True}], [{"bodyHas": "8 events"}, {"checked": lab("^\\s*Music\\s*$"), "is": False}]),
       C("live", "accessibility", [], [{"count": {"css": "[aria-live],[role=status]"}, "min": 1}]),
       C("mobile", "responsive", [ty("Music")], [{"bodyHas": "2 events"}, {"noHScroll": True}], vp=390)]))
    nt = lambda t: [F("New note", t), {"click": b("Add note")}]
    ed = lambda n: {"click": b("Edit " + n)}
    o.append(T("A3", "editable records with undo", "accA", "Task notes",
      "H1 'Task notes'. List of notes initially 'Buy stamps', 'Call dentist', 'Plan trip' (in that order), each with buttons 'Edit <title>' and 'Delete <title>'. Add: text input labelled 'New note' and button 'Add note' (appends at the end, clears the input; blank shows 'Note cannot be empty'). "
      "Edit replaces that note's title with a text input labelled 'Edit note' (prefilled, focused) and buttons 'Save' and 'Cancel'; Enter saves and Escape cancels; saving blank shows 'Note cannot be empty' and stays in edit mode; after Save or Cancel focus returns to that note's Edit button. "
      "There is a single-level undo: after Delete or a successful Save a status message ('Deleted \"<title>\"' or 'Updated \"<title>\"') appears with a button 'Undo'; Undo restores the previous state exactly (deleted note back at its original position; edited note back to its old title) and the message disappears. A new action replaces the previous undo.",
      ["Task notes", "Buy stamps", "Call dentist", "Plan trip", "New note", "Add note"],
      [C("initial", "functional", [], [{"order": ["Buy stamps", "Call dentist", "Plan trip"]}]),
       C("add", "interaction", nt("Pay rent"), [{"order": ["Plan trip", "Pay rent"]}, {"value": lab("New note"), "is": "^$"}]),
       C("add_empty", "error_states", [{"click": b("Add note")}], [{"bodyHas": "Note cannot be empty"}]),
       C("edit_save", "interaction", [ed("Call dentist"), F("Edit note", "Call doctor"), {"click": b("^Save$")}], [{"bodyHas": "Call doctor"}, {"bodyNot": "Call dentist"}, {"order": ["Buy stamps", "Call doctor", "Plan trip"]}]),
       C("edit_prefill", "functional", [ed("Call dentist")], [{"value": lab("Edit note"), "is": "^Call dentist$"}, {"focused": lab("Edit note")}]),
       C("edit_cancel", "interaction", [ed("Call dentist"), F("Edit note", "Zed"), {"click": b("^Cancel$")}], [{"bodyHas": "Call dentist"}, {"bodyNot": "Zed"}]),
       C("edit_blank", "error_states", [ed("Call dentist"), F("Edit note", ""), {"click": b("^Save$")}], [{"bodyHas": "Note cannot be empty"}, {"visible": b("^Save$")}]),
       C("enter_esc", "keyboard", [ed("Plan trip"), F("Edit note", "Plan holiday"), {"press": "Enter"}, ed("Buy stamps"), F("Edit note", "Q"), {"press": "Escape"}], [{"bodyHas": "Plan holiday"}, {"bodyHas": "Buy stamps"}, {"hidden": lab("Edit note")}]),
       C("focus_back", "keyboard", [ed("Call dentist"), {"click": b("^Cancel$")}], [{"focused": b("Edit Call dentist")}]),
       C("delete", "interaction", [{"click": b("Delete Call dentist")}], [{"bodyHas": "Deleted .Call dentist."}, {"visible": b("^Undo$")}]),
       C("undo_delete", "functional", [{"click": b("Delete Call dentist")}, {"click": b("^Undo$")}], [{"order": ["Buy stamps", "Call dentist", "Plan trip"]}, {"hidden": b("^Undo$")}]),
       C("undo_edit", "functional", [ed("Plan trip"), F("Edit note", "Plan holiday"), {"click": b("^Save$")}, {"click": b("^Undo$")}], [{"bodyHas": "Plan trip"}, {"bodyNot": "Plan holiday"}]),
       C("undo_replaced", "functional", [{"click": b("Delete Buy stamps")}, {"click": b("Delete Plan trip")}, {"click": b("^Undo$")}], [{"bodyHas": "Plan trip"}, {"bodyNot": "Buy stamps"}]),
       C("mobile", "responsive", nt("Pay rent") + [{"click": b("Delete Pay rent")}], [{"bodyHas": "Deleted"}, {"noHScroll": True}], vp=390)]))
    th = lambda n: b("Sort by " + n)
    rows = ["Ana", "Bo", "Cy", "Di"]
    o.append(T("A4", "sortable editable table", "accA", "Team roster",
      "H1 'Team roster'. A real HTML table with column headers Name, Role, Age and rows in this initial order: Ana (Engineer, 31), Bo (Designer, 27), Cy (Manager, 45), Di (Engineer, 38). "
      "Name and Age headers contain buttons 'Sort by Name' and 'Sort by Age': first click sorts ascending, clicking the same one again toggles descending; sorting by another column starts ascending; the active header (th) has aria-sort 'ascending' or 'descending', others none. Name sorts alphabetically, Age numerically. "
      "Each row has a select labelled 'Role for <Name>' (Engineer, Designer, Manager) and a number input labelled 'Age for <Name>'. Changing a role updates the summary line 'Engineers: 2, Designers: 1, Managers: 1' immediately. Editing an age to a value 18-99 commits on change and re-sorts if Age is the active sort; any other value shows 'Age must be 18-99' next to that row and the previous valid age is kept in the data (the field keeps showing what was typed and the message stays until a valid value is entered). Edits survive re-sorting.",
      ["Team roster", "Name", "Role", "Age", "Ana", "Di"],
      [C("initial", "functional", [], [{"order": rows}, {"bodyHas": "Engineers: 2, Designers: 1, Managers: 1"}]),
       C("age_asc", "functional", [{"click": th("Age")}], [{"order": ["Bo", "Ana", "Di", "Cy"]}]),
       C("age_desc", "functional", [{"click": th("Age")}, {"click": th("Age")}], [{"order": ["Cy", "Di", "Ana", "Bo"]}]),
       C("name_desc", "functional", [{"click": th("Name")}, {"click": th("Name")}], [{"order": ["Di", "Cy", "Bo", "Ana"]}]),
       C("switch_asc", "interaction", [{"click": th("Age")}, {"click": th("Age")}, {"click": th("Name")}], [{"order": rows}]),
       C("aria_sort", "accessibility", [{"click": th("Age")}], [{"attr": {"css": "th[aria-sort]"}, "name": "aria-sort", "value": "ascending"}, {"count": {"css": "th[aria-sort=ascending],th[aria-sort=descending]"}, "eq": 1}]),
       C("table_semantics", "accessibility", [], [{"count": {"css": "table th"}, "min": 3}, {"count": {"css": "table tbody tr"}, "eq": 4}]),
       C("role_summary", "interaction", [{"select": lab("Role for Bo"), "value": "Manager"}], [{"bodyHas": "Engineers: 2, Designers: 0, Managers: 2"}]),
       C("age_resort", "functional", [{"click": th("Age")}, F("Age for Cy", "20"), {"press": "Tab"}], [{"order": ["Cy", "Bo", "Ana", "Di"]}]),
       C("edit_survives", "functional", [F("Age for Ana", "60"), {"press": "Tab"}, {"click": th("Age")}, {"click": th("Name")}], [{"value": lab("Age for Ana"), "is": "^60$"}, {"order": rows}]),
       C("age_invalid", "error_states", [F("Age for Bo", "7"), {"press": "Tab"}], [{"bodyHas": "Age must be 18-99"}]),
       C("invalid_not_sorted", "error_states", [{"click": th("Age")}, F("Age for Cy", "7"), {"press": "Tab"}], [{"order": ["Bo", "Ana", "Di", "Cy"]}]),
       C("mobile", "responsive", [{"click": th("Age")}], [{"order": ["Bo", "Ana", "Di", "Cy"]}, {"noHScroll": True}], vp=390)]))
    return o

def sel2():
    o = []
    tot, ppl = lab("Total amount"), lab("People")
    o.append(T("S4", "calculator with rounding", "sel2", "Expense splitter",
      "H1 'Expense splitter'. Number inputs labelled 'Total amount' (empty by default) and 'People' (default 2), select labelled 'Tip' (0%, 10%, 15%, 20%; default 0%) and button 'Reset'. Results update live as the user types (no calculate button) once the inputs are valid; results are hidden otherwise. "
      "Results lines: 'Total with tip: $X' and 'Per person: $Y' with exactly two decimals; tip applies to the total; Per person = total with tip / people rounded to the nearest cent (half up). If people * Per person differs from Total with tip, add the line 'Rounding difference: $D' (D = total with tip minus people*Per person, absolute value, two decimals); otherwise omit it. "
      "Validation: total missing or <= 0 shows 'Enter an amount greater than 0'; people not a whole number from 1 to 20 shows 'Enter 1 to 20 people'; errors are announced to assistive technology and the corresponding input gets aria-invalid=true. Reset restores defaults and hides results and errors.",
      ["Expense splitter", "Total amount", "People", "Tip", "Reset"],
      [C("start", "functional", [], [{"bodyNot": "Per person"}]),
       C("basic", "functional", [F("Total amount", "100")], [{"bodyHas": "Total with tip: \\$100.00"}, {"bodyHas": "Per person: \\$50.00"}]),
       C("tip", "functional", [F("Total amount", "100"), {"select": lab("Tip"), "value": "10%"}], [{"bodyHas": "Total with tip: \\$110.00"}, {"bodyHas": "Per person: \\$55.00"}]),
       C("rounding", "functional", [F("Total amount", "100"), F("People", "3")], [{"bodyHas": "Per person: \\$33.33"}, {"bodyHas": "Rounding difference: \\$0.01"}]),
       C("no_diff", "functional", [F("Total amount", "100"), F("People", "4")], [{"bodyHas": "Per person: \\$25.00"}, {"bodyNot": "Rounding difference"}]),
       C("half_up", "functional", [F("Total amount", "0.05"), F("People", "2")], [{"bodyHas": "Per person: \\$0.03"}, {"bodyHas": "Rounding difference: \\$0.01"}]),
       C("tip_cents", "functional", [F("Total amount", "12.50"), {"select": lab("Tip"), "value": "15%"}, F("People", "1")], [{"bodyHas": "Total with tip: \\$14.38"}, {"bodyHas": "Per person: \\$14.38"}]),
       C("err_amount", "error_states", [F("Total amount", "0")], [{"bodyHas": "Enter an amount greater than 0"}, {"bodyNot": "Per person"}]),
       C("err_people", "error_states", [F("Total amount", "50"), F("People", "21")], [{"bodyHas": "Enter 1 to 20 people"}, {"bodyNot": "Per person"}]),
       C("err_fraction", "error_states", [F("Total amount", "50"), F("People", "2.5")], [{"bodyHas": "Enter 1 to 20 people"}]),
       C("aria_invalid", "accessibility", [F("Total amount", "-5")], [{"attr": tot, "name": "aria-invalid", "value": "true"}]),
       C("reset", "interaction", [F("Total amount", "100"), F("People", "4"), {"click": b("^Reset$")}], [{"value": ppl, "is": "^2$"}, {"value": tot, "is": "^$"}, {"bodyNot": "Per person"}]),
       C("mobile", "responsive", [F("Total amount", "100")], [{"bodyHas": "Per person: \\$50.00"}, {"noHScroll": True}], vp=390)]))
    mv = lambda n, d: b("Move " + n + " " + d)
    o.append(T("S5", "kanban with keyboard moves", "sel2", "Sprint board",
      "H1 'Sprint board'. Three columns, each a group (role group) labelled by its heading with a card count: 'To do (2)', 'Doing (1)', 'Done (0)'. Initial cards: To do: 'Write spec', 'Build UI'; Doing: 'Review PR'; Done: none. Each card shows its title and has buttons 'Move <title> left' and 'Move <title> right' (aria-label) plus is itself focusable as a button named exactly the title. "
      "Moving appends the card to the END of the target column, updates the counts, keeps keyboard focus on that card's title button, and announces 'Moved <title> to <Column>' politely. With a card's title button focused, ArrowRight / ArrowLeft move it right/left; at the first/last column the move does nothing (the corresponding move button is disabled). "
      "Add: text input labelled 'New card' and button 'Add card' appends to To do and clears the input; blank shows 'Enter a card title'.",
      ["Sprint board", "To do (2)", "Doing (1)", "Done (0)", "Write spec", "Build UI", "Review PR"],
      [C("initial", "functional", [], [{"order": ["To do (2)", "Write spec", "Build UI", "Doing (1)", "Review PR", "Done (0)"]}]),
       C("move_btn", "interaction", [{"click": mv("Write spec", "right")}], [{"order": ["To do (1)", "Build UI", "Doing (2)", "Review PR", "Write spec", "Done (0)"]}]),
       C("move_key", "interaction", [{"click": b("^Review PR$")}, {"press": "ArrowRight"}], [{"order": ["Doing (0)", "Done (1)", "Review PR"]}]),
       C("move_left", "interaction", [{"click": b("^Review PR$")}, {"press": "ArrowLeft"}], [{"order": ["To do (3)", "Write spec", "Build UI", "Review PR", "Doing (0)"]}]),
       C("focus_kept", "keyboard", [{"click": b("^Review PR$")}, {"press": "ArrowRight"}], [{"focused": b("^Review PR$")}]),
       C("focus_kept_btn", "keyboard", [{"click": mv("Build UI", "right")}], [{"focused": b("^Build UI$")}]),
       C("two_moves", "interaction", [{"click": b("^Review PR$")}, {"press": "ArrowRight"}, {"press": "ArrowRight"}], [{"bodyHas": "Done \\(1\\)"}, {"bodyHas": "Doing \\(0\\)"}]),
       C("boundary", "error_states", [{"click": b("^Write spec$")}, {"press": "ArrowLeft"}], [{"bodyHas": "To do \\(2\\)"}, {"disabled": mv("Write spec", "left")}]),
       C("boundary_right", "error_states", [{"click": b("^Review PR$")}, {"press": "ArrowRight"}, {"press": "ArrowRight"}], [{"bodyHas": "Done \\(1\\)"}, {"disabled": mv("Review PR", "right")}]),
       C("announce", "accessibility", [{"click": mv("Write spec", "right")}], [{"bodyHas": "Moved Write spec to Doing"}, {"count": {"css": "[aria-live],[role=status]"}, "min": 1}]),
       C("groups", "accessibility", [], [{"count": {"role": "group"}, "min": 3}]),
       C("add", "functional", [F("New card", "Deploy"), {"click": b("Add card")}], [{"order": ["Build UI", "Deploy", "Doing (1)"]}, {"bodyHas": "To do \\(3\\)"}]),
       C("add_blank", "error_states", [{"click": b("Add card")}], [{"bodyHas": "Enter a card title"}]),
       C("mobile", "responsive", [{"click": mv("Write spec", "right")}], [{"bodyHas": "Doing \\(2\\)"}, {"noHScroll": True}], vp=390)]))
    pw, cf = lab("^Password$"), lab("Confirm password")
    mk = lambda v: [F("^Password$", v)]
    o.append(T("S6", "live validation form", "sel2", "Create password",
      "H1 'Create password'. Password input (type=password) labelled 'Password', password input labelled 'Confirm password', checkbox 'Show password', button 'Create account'. A list of four rules, each line starting with 'OK: ' when met or 'Missing: ' when not, updating on every keystroke: 'At least 10 characters', 'Upper and lower case letters', 'A number', 'No spaces' (No spaces is met for the empty password too, so initially it is 'OK: No spaces' and the other three are 'Missing: '). "
      "A line 'Strength: Weak' (0-2 of the four rules met; this includes the empty password), 'Strength: Fair' (3 met) or 'Strength: Strong' (4 met). 'Show password' toggles BOTH inputs between type password and text. "
      "If Confirm password is non-empty and differs from Password show 'Passwords do not match' (live). 'Create account' is disabled until all four rules are met AND the confirmation matches; activating it replaces the form with 'Password set'.",
      ["Create password", "Password", "Confirm password", "Show password", "Create account"],
      [C("initial", "functional", [], [{"bodyHas": "Missing: At least 10 characters"}, {"bodyHas": "OK: No spaces"}, {"bodyHas": "Strength: Weak"}, {"disabled": b("Create account")}]),
       C("length", "functional", mk("abcdefghijk"), [{"bodyHas": "OK: At least 10 characters"}, {"bodyHas": "Missing: Upper and lower case letters"}]),
       C("case_num", "functional", mk("Abc1"), [{"bodyHas": "OK: Upper and lower case letters"}, {"bodyHas": "OK: A number"}, {"bodyHas": "Missing: At least 10 characters"}]),
       C("space", "functional", mk("Abc 1"), [{"bodyHas": "Missing: No spaces"}]),
       C("fair", "functional", mk("Abcdefghij"), [{"bodyHas": "Strength: Fair"}]),
       C("strong", "functional", mk("Abcdefghi1"), [{"bodyHas": "Strength: Strong"}, {"bodyNot": "Missing:"}]),
       C("mismatch", "error_states", mk("Abcdefghi1") + [F("Confirm password", "Abcdefghi2")], [{"bodyHas": "Passwords do not match"}, {"disabled": b("Create account")}]),
       C("match_enable", "interaction", mk("Abcdefghi1") + [F("Confirm password", "Abcdefghi1")], [{"bodyNot": "Passwords do not match"}, {"enabled": b("Create account")}]),
       C("confirm_first", "error_states", [F("Confirm password", "x")], [{"bodyHas": "Passwords do not match"}]),
       C("weak_disabled", "error_states", mk("abc") + [F("Confirm password", "abc")], [{"disabled": b("Create account")}]),
       C("success", "functional", mk("Abcdefghi1") + [F("Confirm password", "Abcdefghi1"), {"click": b("Create account")}], [{"bodyHas": "Password set"}]),
       C("show", "interaction", mk("Abcdefghi1") + [{"check": lab("Show password")}], [{"attr": pw, "name": "type", "value": "^text$"}, {"attr": cf, "name": "type", "value": "^text$"}]),
       C("hide", "interaction", [{"check": lab("Show password")}, {"uncheck": lab("Show password")}], [{"attr": pw, "name": "type", "value": "^password$"}]),
       C("live_rules", "accessibility", [], [{"count": {"css": "[aria-live],[role=status]"}, "min": 1}]),
       C("mobile", "responsive", mk("Abcdefghi1") + [F("Confirm password", "Abcdefghi1"), {"click": b("Create account")}], [{"bodyHas": "Password set"}, {"noHScroll": True}], vp=390)]))
    return o

def accB():
    o = []
    sq = lambda q: [F("Search users", q), {"click": b("^Search$")}]
    o.append(T("B1", "async search with states", "accB", "User search",
      "H1 'User search'. Text input labelled 'Search users', button 'Search' (Enter in the input also searches). Users: Ana Silva, Ben Okoye, Carla Mendes, Dan Petrov, Eva Silva, Finn Olsen. Initially the text 'Type a name to search' is shown. "
      "Searching an empty/blank query shows 'Enter a name to search' (announced) and makes no request. Otherwise a simulated request runs: show 'Searching' (and no stale results) while it is pending. The request resolves after 700 ms when the query contains 'silva' (case-insensitive) and after 200 ms for any other query. "
      "On success list matching users (case-insensitive substring of the name, in the order above) under a line 'N results' ('1 result' for one); no match shows 'No users found for \"<query>\"'. SPECIAL: the query 'error' (any case) makes the FIRST such request in a page load fail after 200 ms with the announced message 'Search failed. Please try again.' and a button 'Retry'; Retry re-runs the same query and (like any later request) succeeds normally. "
      "Requests can overlap: only the response to the most recently submitted search may ever be displayed; responses of superseded requests must be ignored.",
      ["User search", "Search users", "Search", "Type a name to search"],
      [C("idle", "functional", [], [{"bodyHas": "Type a name to search"}]),
       C("loading", "interaction", sq("ana"), [{"bodyHas": "Searching"}]),
       C("results", "functional", sq("silva"), [{"bodyHas": "2 results"}, {"order": ["Ana Silva", "Eva Silva"]}, {"bodyNot": "Ben Okoye"}], settle=1100),
       C("singular", "text", sq("ben"), [{"bodyHas": "1 result"}, {"bodyNot": "1 results"}, {"bodyHas": "Ben Okoye"}], settle=500),
       C("case", "functional", sq("BEN"), [{"bodyHas": "Ben Okoye"}], settle=500),
       C("substring", "functional", sq("an"), [{"bodyHas": "2 results"}, {"order": ["Ana Silva", "Dan Petrov"]}, {"bodyNot": "Finn Olsen"}], settle=500),
       C("empty", "error_states", sq("zzz"), [{"bodyHas": "No users found for .zzz."}], settle=500),
       C("blank", "error_states", [{"click": b("^Search$")}], [{"bodyHas": "Enter a name to search"}, {"bodyNot": "Searching"}]),
       C("error", "error_states", sq("error"), [{"bodyHas": "Search failed. Please try again."}, {"visible": b("^Retry$")}], settle=500),
       C("retry", "error_states", sq("error") + [{"wait": 500}, {"click": b("^Retry$")}], [{"bodyHas": "No users found for .error."}, {"bodyNot": "Search failed"}], settle=500),
       C("stale", "interaction", sq("silva") + sq("ben"), [{"bodyHas": "1 result"}, {"bodyHas": "Ben Okoye"}, {"bodyNot": "Ana Silva"}], settle=1200),
       C("enter", "keyboard", [F("Search users", "dan"), {"press": "Enter"}], [{"bodyHas": "Dan Petrov"}], settle=500),
       C("live", "accessibility", sq("zzz"), [{"count": {"css": "[aria-live],[role=status],[role=alert]"}, "min": 1}], settle=500),
       C("mobile", "responsive", sq("silva"), [{"bodyHas": "2 results"}, {"noHScroll": True}], vp=390, settle=1100)]))
    pr = lambda c: [F("Promo code", c), {"click": b("^Apply$")}]
    rm = lambda n: {"click": b("Remove " + n)}
    qty = lambda n, v: [F("Quantity for " + n, str(v)), {"press": "Tab"}]
    o.append(T("B2", "cart with promo rules", "accB", "Cart",
      "H1 'Cart'. Items (name, unit price, quantity): Notebook $12.50 x2, Pen $3.20 x5, Bag $48.00 x1. Each row shows a 'Line total: $X' and has a number input labelled 'Quantity for <name>' (whole number 1-9; committed on change) and a button 'Remove <name>'. Quantity outside 1-9 or not a whole number shows 'Quantity must be 1-9' and leaves the cart data unchanged. "
      "Summary lines (exact format, two decimals): 'Subtotal: $S'; 'Discount: -$D' (only when a promo is applied and D > 0); 'Shipping: $H'; 'Tax: $T'; 'Total: $G'. Shipping is $6.00 unless the subtotal AFTER discount is at least $75.00, then $0.00. Tax is 8% of the subtotal after discount, rounded half up to the cent (shipping is not taxed). Total = discounted subtotal + tax + shipping. "
      "Promo: text input labelled 'Promo code' and button 'Apply' (codes are case-insensitive). 'SAVE10' = 10% off the subtotal (discount rounded half up to the cent); 'FIVEOFF' = $5.00 off, only valid when subtotal >= $50.00, otherwise show 'FIVEOFF needs a subtotal of at least $50.00' and do not apply; 'FREESHIP' = shipping $0.00 (no discount line). Any other code shows 'Invalid promo code'. On success show 'Applied <CODE>' (uppercase code). "
      "Only one promo is active: applying another replaces it. A button 'Remove promo' removes the active promo. If later changes make the active promo invalid (FIVEOFF with subtotal below $50.00) it is removed automatically and the message 'FIVEOFF no longer applies' is shown. When all items are removed show 'Your cart is empty' and hide the summary and promo controls.",
      ["Cart", "Notebook", "Pen", "Bag", "Subtotal", "Promo code", "Apply", "Total"],
      [C("initial", "functional", [], [{"bodyHas": "Subtotal: \\$89.00"}, {"bodyHas": "Shipping: \\$0.00"}, {"bodyHas": "Tax: \\$7.12"}, {"bodyHas": "Total: \\$96.12"}, {"bodyNot": "Discount"}]),
       C("save10", "functional", pr("SAVE10"), [{"bodyHas": "Applied SAVE10"}, {"bodyHas": "Discount: -\\$8.90"}, {"bodyHas": "Tax: \\$6.41"}, {"bodyHas": "Total: \\$86.51"}]),
       C("lower", "functional", pr("save10"), [{"bodyHas": "Applied SAVE10"}, {"bodyHas": "Total: \\$86.51"}]),
       C("fiveoff", "functional", pr("FIVEOFF"), [{"bodyHas": "Discount: -\\$5.00"}, {"bodyHas": "Tax: \\$6.72"}, {"bodyHas": "Total: \\$90.72"}]),
       C("invalid", "error_states", pr("NOPE"), [{"bodyHas": "Invalid promo code"}, {"bodyHas": "Total: \\$96.12"}]),
       C("replace", "interaction", pr("SAVE10") + pr("FIVEOFF"), [{"bodyHas": "Discount: -\\$5.00"}, {"bodyNot": "8\\.90"}, {"bodyHas": "Applied FIVEOFF"}]),
       C("remove_promo", "interaction", pr("SAVE10") + [{"click": b("Remove promo")}], [{"bodyNot": "Discount"}, {"bodyHas": "Total: \\$96.12"}]),
       C("remove_item", "functional", [rm("Bag")], [{"bodyHas": "Subtotal: \\$41.00"}, {"bodyHas": "Shipping: \\$6.00"}, {"bodyHas": "Tax: \\$3.28"}, {"bodyHas": "Total: \\$50.28"}]),
       C("min_fiveoff", "error_states", [rm("Bag")] + pr("FIVEOFF"), [{"bodyHas": "FIVEOFF needs a subtotal of at least \\$50.00"}, {"bodyNot": "Discount"}]),
       C("auto_remove", "error_states", pr("FIVEOFF") + [rm("Bag")], [{"bodyHas": "FIVEOFF no longer applies"}, {"bodyNot": "Discount"}, {"bodyHas": "Total: \\$50.28"}]),
       C("save10_ship", "functional", [rm("Bag")] + pr("SAVE10"), [{"bodyHas": "Discount: -\\$4.10"}, {"bodyHas": "Shipping: \\$6.00"}, {"bodyHas": "Tax: \\$2.95"}, {"bodyHas": "Total: \\$45.85"}]),
       C("freeship", "functional", [rm("Bag")] + pr("FREESHIP"), [{"bodyHas": "Shipping: \\$0.00"}, {"bodyHas": "Total: \\$44.28"}, {"bodyNot": "Discount"}]),
       C("qty", "interaction", qty("Notebook", 4), [{"bodyHas": "Subtotal: \\$114.00"}, {"bodyHas": "Total: \\$123.12"}]),
       C("qty_rounding", "functional", qty("Pen", 9), [{"bodyHas": "Subtotal: \\$101.80"}, {"bodyHas": "Tax: \\$8.14"}, {"bodyHas": "Total: \\$109.94"}]),
       C("qty_invalid", "error_states", qty("Notebook", 10), [{"bodyHas": "Quantity must be 1-9"}, {"bodyHas": "Subtotal: \\$89.00"}]),
       C("qty_zero", "error_states", qty("Notebook", 0), [{"bodyHas": "Quantity must be 1-9"}, {"bodyHas": "Subtotal: \\$89.00"}]),
       C("empty", "error_states", [rm("Notebook"), rm("Pen"), rm("Bag")], [{"bodyHas": "Your cart is empty"}, {"bodyNot": "Subtotal"}, {"hidden": lab("Promo code")}]),
       C("mobile", "responsive", pr("SAVE10"), [{"bodyHas": "Total: \\$86.51"}, {"noHScroll": True}], vp=390)]))
    ti = lambda n: role("treeitem", "^" + n + "$")
    o.append(T("B3", "keyboard tree navigation", "accB", "File browser",
      "H1 'File browser'. An ARIA tree (role tree, labelled 'Files') of treeitems; the accessible name of every treeitem is EXACTLY its label (use aria-label on items that contain a nested group). Structure: Documents (folder: Reports (folder: Q1.pdf, Q2.pdf), CV.docx), Photos (folder: Trip.jpg), notes.txt. All folders start collapsed; the children of a collapsed folder are not displayed. Folders have aria-expanded true/false; files have none. "
      "Roving tabindex: exactly one treeitem has tabindex 0 (initially Documents, afterwards the last focused one), all others -1, so Tab enters the tree on that item. Keys with focus on a treeitem: ArrowDown/ArrowUp move to the next/previous VISIBLE item (no wrap); ArrowRight on a collapsed folder expands it (focus stays), on an expanded folder moves focus to its first child, on a file does nothing; ArrowLeft on an expanded folder collapses it, otherwise moves focus to the parent folder (nothing at top level); Home/End go to the first/last visible item; Enter or Space on a file selects it and shows the text 'Selected: <label>' (selected item has aria-selected=true); on a folder Enter/Space toggles it. A mouse click on a folder toggles it and on a file selects it.",
      ["File browser", "Documents", "Photos", "notes.txt"],
      [C("tree", "accessibility", [], [{"visible": role("tree", "Files")}, {"count": role("treeitem"), "eq": 3}]),
       C("tab_in", "keyboard", [{"press": "Tab"}], [{"focused": ti("Documents")}]),
       C("expand", "interaction", [{"press": "Tab"}, {"press": "ArrowRight"}], [{"count": role("treeitem"), "eq": 5}, {"visible": ti("CV.docx")}, {"focused": ti("Documents")}]),
       C("aria_expanded", "accessibility", [{"press": "Tab"}, {"press": "ArrowRight"}], [{"attr": ti("Documents"), "name": "aria-expanded", "value": "true"}, {"attr": ti("Photos"), "name": "aria-expanded", "value": "false"}]),
       C("down", "interaction", [{"press": "Tab"}, {"press": "ArrowDown"}], [{"focused": ti("Photos")}]),
       C("down_open", "interaction", [{"press": "Tab"}, {"press": "ArrowRight"}, {"press": "ArrowDown"}], [{"focused": ti("Reports")}]),
       C("right_child", "interaction", [{"press": "Tab"}, {"press": "ArrowRight"}, {"press": "ArrowRight"}], [{"focused": ti("Reports")}]),
       C("deep", "functional", [{"press": "Tab"}, {"press": "ArrowRight"}, {"press": "ArrowRight"}, {"press": "ArrowRight"}, {"press": "ArrowRight"}], [{"focused": ti("Q1.pdf")}, {"visible": ti("Q2.pdf")}]),
       C("collapse", "interaction", [{"press": "Tab"}, {"press": "ArrowRight"}, {"press": "ArrowLeft"}], [{"count": role("treeitem"), "eq": 3}]),
       C("left_parent", "interaction", [{"press": "Tab"}, {"press": "ArrowRight"}, {"press": "ArrowDown"}, {"press": "ArrowLeft"}], [{"focused": ti("Documents")}, {"visible": ti("Reports")}]),
       C("end_home", "interaction", [{"press": "Tab"}, {"press": "ArrowRight"}, {"press": "End"}, {"press": "Home"}], [{"focused": ti("Documents")}]),
       C("end", "interaction", [{"press": "Tab"}, {"press": "ArrowRight"}, {"press": "End"}], [{"focused": ti("notes.txt")}]),
       C("up", "interaction", [{"press": "Tab"}, {"press": "End"}, {"press": "ArrowUp"}], [{"focused": ti("Photos")}]),
       C("no_wrap", "error_states", [{"press": "Tab"}, {"press": "ArrowUp"}], [{"focused": ti("Documents")}]),
       C("select", "functional", [{"press": "Tab"}, {"press": "ArrowDown"}, {"press": "ArrowDown"}, {"press": "Enter"}], [{"bodyHas": "Selected: notes.txt"}, {"attr": ti("notes.txt"), "name": "aria-selected", "value": "true"}]),
       C("space_folder", "interaction", [{"press": "Tab"}, {"press": "Space"}], [{"visible": ti("Reports")}]),
       C("click_folder", "interaction", [{"click": ti("Photos")}], [{"visible": ti("Trip.jpg")}]),
       C("roving", "accessibility", [{"press": "Tab"}, {"press": "ArrowDown"}], [{"count": {"css": "[role=treeitem][tabindex='0']"}, "eq": 1}, {"attr": ti("Photos"), "name": "tabindex", "value": "^0$"}]),
       C("mobile", "responsive", [{"press": "Tab"}, {"press": "ArrowRight"}], [{"visible": ti("Reports")}, {"noHScroll": True}], vp=390)]))
    mst, em, sms, dg = lab("Enable notifications"), lab("^Email$"), lab("^SMS$"), lab("Digest frequency")
    on = [{"check": mst}]
    sv = {"click": b("Save settings")}
    o.append(T("B4", "settings with dependent controls", "accB", "Notification settings",
      "H1 'Notification settings'. Checkbox 'Enable notifications' (default off). Checkboxes 'Email', 'SMS', 'Push' (default off); select 'Digest frequency' (Instant, Hourly, Daily; default Daily); checkbox 'Quiet hours' (default off) with time inputs labelled 'From' (22:00) and 'To' (07:00); button 'Save settings'; button 'Reset to defaults'. "
      "Dependencies: while 'Enable notifications' is off, Email, SMS, Push, Quiet hours, Digest frequency, From and To are all disabled. When on, Email, SMS, Push and Quiet hours are enabled; 'Digest frequency' is enabled only if at least one of Email/SMS/Push is checked; From/To are enabled only if Quiet hours is checked. "
      "Text input 'Email address' is visible only while notifications are on AND Email is checked; text input 'Phone number' only while on AND SMS is checked (hidden otherwise). Turning the master switch off or unchecking a channel never clears values: re-enabling restores every checked state and typed value. "
      "Save settings with notifications OFF always succeeds. With notifications on it validates in order showing ONE message and focusing the field: Email checked with an invalid address 'Enter a valid email address'; SMS checked with a phone that is not 7-15 digits 'Enter a valid phone number'; Quiet hours on with From equal to To 'Choose different start and end times'. Success shows the status 'Settings saved'. Errors are announced to assistive technology. 'Reset to defaults' restores all defaults and clears messages.",
      ["Notification settings", "Enable notifications", "Email", "SMS", "Push", "Digest frequency", "Quiet hours", "Save settings"],
      [C("initial", "functional", [], [{"disabled": em}, {"disabled": dg}, {"disabled": lab("Quiet hours")}, {"hidden": lab("Email address")}]),
       C("enable", "interaction", on, [{"enabled": em}, {"enabled": sms}, {"enabled": lab("^Push$")}, {"disabled": dg}]),
       C("digest", "interaction", on + [{"check": em}], [{"enabled": dg}]),
       C("digest_off", "interaction", on + [{"check": em}, {"uncheck": em}], [{"disabled": dg}]),
       C("email_field", "interaction", on + [{"check": em}], [{"visible": lab("Email address")}, {"hidden": lab("Phone number")}]),
       C("phone_field", "interaction", on + [{"check": sms}], [{"visible": lab("Phone number")}, {"hidden": lab("Email address")}]),
       C("quiet", "interaction", on + [{"check": lab("Quiet hours")}], [{"enabled": lab("^From$")}, {"enabled": lab("^To$")}]),
       C("err_email", "error_states", on + [{"check": em}, F("Email address", "nope"), sv], [{"bodyHas": "Enter a valid email address"}, {"focused": lab("Email address")}]),
       C("err_phone", "error_states", on + [{"check": sms}, F("Phone number", "12ab"), sv], [{"bodyHas": "Enter a valid phone number"}, {"focused": lab("Phone number")}]),
       C("err_times", "error_states", on + [{"check": lab("Quiet hours")}, F("From", "08:00"), F("To", "08:00"), sv], [{"bodyHas": "Choose different start and end times"}]),
       C("order", "error_states", on + [{"check": em}, {"check": sms}, sv], [{"bodyHas": "Enter a valid email address"}, {"bodyNot": "valid phone"}]),
       C("save_ok", "functional", on + [{"check": lab("^Push$")}, sv], [{"bodyHas": "Settings saved"}]),
       C("save_valid_email", "functional", on + [{"check": em}, F("Email address", "a@b.co"), {"check": sms}, F("Phone number", "5551234"), sv], [{"bodyHas": "Settings saved"}]),
       C("save_off", "functional", [sv], [{"bodyHas": "Settings saved"}]),
       C("save_off_invalid", "error_states", on + [{"check": em}, F("Email address", "nope"), {"uncheck": mst}, sv], [{"bodyHas": "Settings saved"}, {"bodyNot": "Enter a valid"}]),
       C("preserve", "functional", on + [{"check": em}, F("Email address", "a@b.co"), {"uncheck": mst}, {"check": mst}], [{"value": lab("Email address"), "is": "^a@b.co$"}, {"checked": em}]),
       C("hide_off", "interaction", on + [{"check": em}, {"uncheck": mst}], [{"hidden": lab("Email address")}]),
       C("reset", "interaction", on + [{"check": em}, {"check": lab("Quiet hours")}, {"click": b("Reset to defaults")}], [{"checked": mst, "is": False}, {"checked": em, "is": False}, {"disabled": dg}]),
       C("alert", "accessibility", on + [{"check": em}, sv], [{"count": ALERT, "min": 1}]),
       C("mobile", "responsive", on + [{"check": em}, F("Email address", "a@b.co"), sv], [{"bodyHas": "Settings saved"}, {"noHScroll": True}], vp=390)]))
    return o


# module-level helpers for the hardening layer
inc, dec = b("Increase servings"), b("Decrease servings")
nx = b("^Next$"); card = {"role": "radio", "name": "^Card$"}
s1 = [F("Full name", "Ana Gomez"), F("Address", "12 Rua Azul"), F("Postal code", "12345"), {"click": nx}]
s2 = s1 + [{"click": card}, F("Card number", "4111 1111 1111 1111")]
po = {"click": b("Place order")}
ty = lambda n: {"check": lab("^\\s*" + n + "\\s*$")}
nt = lambda t: [F("New note", t), {"click": b("Add note")}]
ed = lambda n: {"click": b("Edit " + n)}
th = lambda n: b("Sort by " + n)
mv = lambda n, d: b("Move " + n + " " + d)
mk = lambda v: [F("^Password$", v)]
sq = lambda q: [F("Search users", q), {"click": b("^Search$")}]
pr = lambda c: [F("Promo code", c), {"click": b("^Apply$")}]
rm = lambda n: {"click": b("Remove " + n)}
qty = lambda n, v: [F("Quantity for " + n, str(v)), {"press": "Tab"}]
ti = lambda n: role("treeitem", "^" + n + "$")
mst, em, sms, dg = lab("Enable notifications"), lab("^Email$"), lab("^SMS$"), lab("Digest frequency")
on = [{"check": mst}]; sv = {"click": b("Save settings")}

# ---- hardening layer (added after calibration showed baseline at ceiling; stated requirements + checks, applied before freeze) ----
def _adds(n, start=3): return [step for k in range(n) for step in (F("New item", "Item%d" % (start + k)), {"click": b("^Add$")})]
HARD = {}
HARD["V1"] = ("Additional rules: The email is trimmed before validation and display. While a submit is pending, pressing Enter again in the email field must NOT start another submit (only real submits count for the 'fail' rule). After a successful subscribe the chosen frequency is saved in localStorage and becomes the default selection after a page reload.", [
  C("trim", "functional", [F("Email address", "  a@b.co  "), {"click": b("^Subscribe$")}], [{"bodyHas": "Subscribed: a@b.co \\(Weekly\\)"}], settle=1200),
  C("no_double", "error_states", [F("Email address", "fail@x.co"), {"press": "Enter"}, {"press": "Enter"}, {"wait": 1300}], [{"bodyHas": "Could not subscribe. Try again."}, {"visible": b("Try again")}]),
  C("freq_persist", "functional", [{"select": lab("Frequency"), "value": "Monthly"}, F("Email address", "a@b.co"), {"click": b("^Subscribe$")}, {"wait": 1200}, {"reload": True}], [{"value": lab("Frequency"), "is": "Monthly"}]),
])
HARD["V2"] = ("Additional rules: Item names are trimmed; the duplicate check ignores case and surrounding spaces. At most 20 items: adding a 21st shows 'List is full (20 items)'. Escape in the New item input clears it. The Undo button disappears as soon as any other add or check action happens.", [
  C("trim_dup", "error_states", [F("New item", "  milk "), {"click": b("^Add$")}], [{"bodyHas": "Already on the list"}]),
  C("esc_clear", "keyboard", [F("New item", "abc"), {"press": "Escape"}], [{"value": lab("New item"), "is": "^$"}]),
  C("undo_gone", "interaction", [{"click": b("Remove Eggs")}] + [F("New item", "Rice"), {"click": b("^Add$")}], [{"hidden": b("^Undo$")}]),
  C("full", "error_states", _adds(17) + [F("New item", "Overflow"), {"click": b("^Add$")}], [{"bodyHas": "List is full \\(20 items\\)"}, {"bodyNot": "Overflow"}]),
])
HARD["V3"] = ("Additional rules: The URL hash reflects the selected tab (#billing, #security, #shipping); loading the page with a hash selects that tab; changing the hash selects the tab. With a tab focused, Tab moves focus into the visible tabpanel (tabindex=0). ArrowUp and ArrowDown do nothing.", [
  C("hash_set", "functional", [{"click": role("tab", "Security")}], [{"urlHas": "#security$"}]),
  C("hash_load", "functional", [{"hash": "#shipping"}, {"reload": True}], [{"bodyHas": "Shipping panel content"}, {"bodyNot": "Billing panel content"}]),
  C("tab_to_panel", "keyboard", [{"click": role("tab", "Billing")}, {"press": "Tab"}], [{"focused": role("tabpanel")}]),
  C("down_noop", "interaction", [{"click": role("tab", "Billing")}, {"press": "ArrowDown"}], [{"focused": role("tab", "Billing")}, {"bodyHas": "Billing panel content"}]),
])
HARD["S1"] = ("Additional rules: Personal leave is limited to 3 days (message 'Personal is limited to 3 days', same validation order position as the Vacation rule). The Note textarea has a live counter 'N/100'; a note longer than 100 characters blocks submit with 'Note is too long'. After success a button 'New request' returns to an empty form.", [
  C("personal", "error_states", [F("Start date", "2026-03-02"), F("End date", "2026-03-05"), {"select": lab("Leave type"), "value": "Personal"}, {"click": b("Submit request")}], [{"bodyHas": "Personal is limited to 3 days"}]),
  C("counter", "functional", [F("Note", "hello")], [{"bodyHas": "5/100"}]),
  C("note_long", "error_states", [F("Start date", "2026-03-02"), F("End date", "2026-03-03"), F("Note", "x" * 101), {"click": b("Submit request")}], [{"bodyHas": "Note is too long"}, {"bodyNot": "Request submitted"}]),
  C("new_request", "interaction", [F("Start date", "2026-03-02"), F("End date", "2026-03-03"), {"click": b("Submit request")}, {"click": b("New request")}], [{"value": lab("Start date"), "is": "^$"}, {"bodyNot": "Request submitted"}]),
])
HARD["S2"] = ("Additional rules: After voting, the user's choice is saved in localStorage and restored after a reload (results with '(your vote)' shown). After 'Change vote' the removal is saved too, so a reload shows the form with no results. Pressing Enter while a radio is focused submits the vote.", [
  C("persist_vote", "functional", [{"click": {"role": "radio", "name": "^Go$"}}, {"click": b("^Vote$")}, {"reload": True}], [{"bodyHas": "Go: 1 vote \\(14%\\)"}, {"bodyHas": "your vote"}]),
  C("persist_change", "functional", [{"click": {"role": "radio", "name": "^Go$"}}, {"click": b("^Vote$")}, {"click": b("Change vote")}, {"reload": True}], [{"visible": b("^Vote$")}, {"bodyNot": "Total votes"}]),
  C("enter_vote", "keyboard", [{"click": {"role": "radio", "name": "^Go$"}}, {"press": "Enter"}], [{"bodyHas": "Total votes: 7"}]),
])
HARD["S3"] = ("Additional rules: The servings value is saved in sessionStorage and restored after a reload. When the scaled Eggs amount is exactly 1 the line reads 'Egg: 1' (singular name). Keyboard: with focus on either stepper button, pressing Home sets servings to 1 and End sets 12.", [
  C("persist", "functional", [{"click": inc}, {"click": inc}, {"reload": True}], [{"bodyHas": "Servings: 6"}, {"bodyHas": "Flour: 300 g"}]),
  C("egg_singular", "text", [{"click": dec}, {"click": dec}], [{"bodyHas": "Servings: 2"}, {"bodyHas": "Egg: 1"}, {"bodyNot": "Eggs: 1"}]),
  C("home_end", "keyboard", [{"click": inc}, {"press": "End"}], [{"bodyHas": "Servings: 12"}]),
  C("home", "keyboard", [{"click": inc}, {"press": "Home"}], [{"bodyHas": "Servings: 1"}]),
])
HARD["A1"] = ("Additional rules: Postal code is trimmed before validating. Every step change moves keyboard focus to the new step's heading (an h2 'Shipping' / 'Payment', tabindex -1). The Card number input formats digits into groups of four separated by single spaces as the user types. After a successful order the saved draft is cleared, so a reload shows an empty step 1.", [
  C("card_format", "functional", s1 + [{"click": card}, F("Card number", "4111111111111111")], [{"value": lab("Card number"), "is": "^4111 1111 1111 1111$"}]),
  C("step_focus", "keyboard", s1, [{"focused": {"role": "heading", "name": "Payment"}}]),
  C("postal_trim", "functional", [F("Full name", "Ana Gomez"), F("Address", "12 Rua Azul"), F("Postal code", " 12345 "), {"click": nx}], [{"bodyHas": "Step 2 of 2"}]),
  C("draft_cleared", "functional", s2 + [po, {"click": b("^Retry$")}, {"reload": True}], [{"bodyHas": "Step 1 of 2"}, {"value": lab("Full name"), "is": "^$"}]),
])
HARD["A2"] = ("Additional rules: A line 'Filters: <list>' summarises active filters: checked types by name, the city if not All cities, and 'search: <text>' for a non-empty search, joined with ', ' in that order; 'Filters: none' when nothing is active. A select labelled 'Sort' (Name A-Z default, Name Z-A, City then name) reorders the list; City then name sorts by city A-Z then name A-Z. The sort is saved in sessionStorage and restored after reload; Reset filters also resets the sort.", [
  C("summary_none", "functional", [], [{"bodyHas": "Filters: none"}]),
  C("summary", "functional", [ty("Music"), ty("Tech"), {"select": lab("City"), "value": "Porto"}, F("Search events", "fest")], [{"bodyHas": "Filters: Music, Tech, Porto, search: fest"}]),
  C("sort_desc", "functional", [{"select": lab("Sort"), "value": "Name Z-A"}], [{"order": ["Wine Walk", "Rock Fest", "Jazz Night", "Food Fair", "Film Night", "Code Camp", "Art Expo", "AI Summit"]}]),
  C("sort_city", "functional", [{"select": lab("Sort"), "value": "City then name"}], [{"order": ["AI Summit", "Art Expo", "Food Fair", "Jazz Night", "Code Camp", "Film Night", "Rock Fest", "Wine Walk"]}]),
  C("sort_persist", "functional", [{"select": lab("Sort"), "value": "Name Z-A"}, {"reload": True}], [{"order": ["Wine Walk", "Rock Fest"]}]),
])
HARD["A3"] = ("Additional rules: Titles are trimmed and limited to 40 characters; a longer title (add or edit) shows 'Note is too long (max 40)' and is not saved. Deleting a note that is currently being edited cancels that edit. Pressing Ctrl+Z while focus is NOT inside a text input triggers the same Undo as the Undo button.", [
  C("too_long", "error_states", nt("x" * 41), [{"bodyHas": "Note is too long \\(max 40\\)"}, {"bodyNot": "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"}]),
  C("trim_title", "functional", nt("  Pay rent  "), [{"order": ["Plan trip", "Pay rent"]}, {"bodyNot": "Pay rent  "}]),
  C("ctrl_z", "keyboard", [{"click": b("Delete Call dentist")}, {"click": {"css": "h1"}}, {"press": "Control+z"}], [{"order": ["Buy stamps", "Call dentist", "Plan trip"]}]),
  C("delete_while_edit", "interaction", [ed("Call dentist"), {"click": b("Delete Plan trip")}], [{"hidden": lab("Edit note")}, {"bodyHas": "Call dentist"}]),
])
HARD["A4"] = ("Additional rules: Below the table an add form has a text input labelled 'New name', a number input labelled 'New age' and a button 'Add member'; the new member gets role Engineer and is inserted respecting the current sort. Empty name shows 'Name is required'; a name that already exists (case-insensitive) shows 'Name already exists'; age outside 18-99 shows 'Age must be 18-99'. The summary line updates.", [
  C("add_member", "functional", [F("New name", "Ed"), F("New age", "29"), {"click": b("Add member")}], [{"order": ["Di", "Ed"]}, {"bodyHas": "Engineers: 3, Designers: 1, Managers: 1"}]),
  C("add_sorted", "functional", [{"click": th("Age")}, F("New name", "Ed"), F("New age", "29"), {"click": b("Add member")}], [{"order": ["Bo", "Ed", "Ana", "Di", "Cy"]}]),
  C("add_dup", "error_states", [F("New name", "ana"), F("New age", "29"), {"click": b("Add member")}], [{"bodyHas": "Name already exists"}]),
  C("add_empty", "error_states", [F("New age", "29"), {"click": b("Add member")}], [{"bodyHas": "Name is required"}]),
  C("add_age", "error_states", [F("New name", "Ed"), F("New age", "5"), {"click": b("Add member")}], [{"bodyHas": "Age must be 18-99"}, {"bodyNot": "Ed"}]),
])
HARD["S4"] = ("Additional rules: The Tip select also has the option 'Custom'; choosing it reveals a number input labelled 'Custom tip %' (0-100, decimals allowed) used as the tip percentage. Outside 0-100 shows 'Enter a tip from 0 to 100' and hides results. Reset also hides the custom input.", [
  C("custom", "functional", [F("Total amount", "100"), {"select": lab("Tip"), "value": "Custom"}, F("Custom tip %", "18")], [{"bodyHas": "Total with tip: \\$118.00"}, {"bodyHas": "Per person: \\$59.00"}]),
  C("custom_err", "error_states", [F("Total amount", "100"), {"select": lab("Tip"), "value": "Custom"}, F("Custom tip %", "120")], [{"bodyHas": "Enter a tip from 0 to 100"}, {"bodyNot": "Per person"}]),
  C("custom_hidden", "interaction", [], [{"hidden": lab("Custom tip %")}]),
])
HARD["S5"] = ("Additional rules: The Doing column holds at most 3 cards: moving a card into a full Doing column does not move it and announces 'Doing is full (limit 3)'. The board (cards and columns) is saved in localStorage and restored after reload.", [
  C("wip_limit", "error_states", [{"click": mv("Write spec", "right")}, {"click": mv("Build UI", "right")}, F("New card", "Deploy"), {"click": b("Add card")}, {"click": mv("Deploy", "right")}], [{"bodyHas": "Doing is full \\(limit 3\\)"}, {"bodyHas": "Doing \\(3\\)"}, {"bodyHas": "To do \\(1\\)"}]),
  C("board_persist", "functional", [{"click": mv("Write spec", "right")}, {"reload": True}], [{"order": ["To do (1)", "Build UI", "Doing (2)", "Review PR", "Write spec", "Done (0)"]}]),
])
HARD["S6"] = ("Additional rules: Pressing Enter in 'Confirm password' activates Create account when it is enabled. A strength element with role=meter has aria-valuenow equal to the number of rules met (0-4), aria-valuemin 0 and aria-valuemax 4.", [
  C("enter_submit", "keyboard", mk("Abcdefghi1") + [F("Confirm password", "Abcdefghi1"), {"press": "Enter"}], [{"bodyHas": "Password set"}]),
  C("meter", "accessibility", mk("Abcdefghi1"), [{"attr": role("meter"), "name": "aria-valuenow", "value": "^4$"}]),
  C("enter_blocked", "error_states", mk("abc") + [F("Confirm password", "abc"), {"press": "Enter"}], [{"bodyNot": "Password set"}]),
])
HARD["B1"] = ("Additional rules: Under 'Recent searches' show up to 3 most recent SUCCESSFUL or empty-result queries as buttons (most recent first, a repeated query moves to the front, trimmed, lowercased); not blank and not failed ones. Clicking one fills the input and searches again. The list is saved in sessionStorage and restored after a reload.", [
  C("recent", "functional", sq("ben") + [{"wait": 400}] + sq("dan"), [{"order": ["Recent searches", "dan", "ben"]}], settle=500),
  C("recent_click", "interaction", sq("ben") + [{"wait": 400}] + sq("dan") + [{"wait": 400}, {"click": b("^ben$")}], [{"bodyHas": "Ben Okoye"}, {"value": lab("Search users"), "is": "^ben$"}], settle=500),
  C("recent_cap", "functional", sq("ben") + [{"wait": 400}] + sq("dan") + [{"wait": 400}] + sq("eva") + [{"wait": 400}] + sq("finn"), [{"order": ["finn", "eva", "dan"]}], settle=500),
  C("recent_persist", "functional", sq("ben") + [{"wait": 400}, {"reload": True}], [{"visible": b("^ben$")}]),
  C("recent_no_blank", "error_states", [{"click": b("^Search$")}], [{"bodyNot": "Recent searches"}]),
])
HARD["B2"] = ("Additional rules: A checkbox 'Gift wrap (+$3.00)' adds a line 'Gift wrap: $3.00'; it is added AFTER the discount, is taxed, and does NOT count toward the $75.00 free-shipping threshold. The cart (quantities, removed items, promo, gift wrap) is saved in localStorage and restored after reload.", [
  C("wrap", "functional", [{"check": lab("Gift wrap")}], [{"bodyHas": "Gift wrap: \\$3.00"}, {"bodyHas": "Tax: \\$7.36"}, {"bodyHas": "Total: \\$99.36"}]),
  C("wrap_save10", "functional", pr("SAVE10") + [{"check": lab("Gift wrap")}], [{"bodyHas": "Tax: \\$6.65"}, {"bodyHas": "Total: \\$89.75"}]),
  C("wrap_ship", "functional", [rm("Bag")] + qty("Notebook", 5) + qty("Pen", 3) + [{"check": lab("Gift wrap")}], [{"bodyHas": "Subtotal: \\$72.10"}, {"bodyHas": "Shipping: \\$6.00"}]),
  C("cart_persist", "functional", qty("Notebook", 4) + pr("SAVE10") + [{"reload": True}], [{"bodyHas": "Applied SAVE10"}, {"bodyHas": "Subtotal: \\$114.00"}]),
])
HARD["B3"] = ("Additional rules: Type-ahead: typing a single printable character moves focus to the next visible item (after the focused one, wrapping) whose label starts with that character, case-insensitive. The set of expanded folders is saved in sessionStorage and restored after a reload.", [
  C("typeahead", "keyboard", [{"press": "Tab"}, {"press": "p"}], [{"focused": ti("Photos")}]),
  C("typeahead_cycle", "keyboard", [{"press": "Tab"}, {"press": "n"}, {"press": "d"}], [{"focused": ti("Documents")}]),
  C("expanded_persist", "functional", [{"press": "Tab"}, {"press": "ArrowRight"}, {"reload": True}], [{"count": role("treeitem"), "eq": 5}]),
])
HARD["B4"] = ("Additional rules: Save settings stores all values in localStorage and they are restored on load; Reset to defaults clears the stored copy. A text 'Unsaved changes' is shown whenever the current values differ from the last saved (or default) values and hidden otherwise (including right after Save or Reset).", [
  C("unsaved_show", "functional", on, [{"bodyHas": "Unsaved changes"}]),
  C("unsaved_hide", "functional", on + [sv], [{"bodyNot": "Unsaved changes"}]),
  C("persist", "functional", on + [{"check": em}, F("Email address", "a@b.co"), sv, {"reload": True}], [{"checked": mst}, {"value": lab("Email address"), "is": "^a@b.co$"}, {"bodyNot": "Unsaved changes"}]),
  C("reset_clears", "functional", on + [sv, {"click": b("Reset to defaults")}, {"reload": True}], [{"checked": mst, "is": False}]),
])

def harden(ts):
    for t in ts:
        h = HARD.get(t["id"])
        if h:
            t["brief"] = t["brief"] + " " + h[0]; t["checks"] = t["checks"] + h[1]
    return ts

SPLITS = {k: (lambda f=f: harden(f())) for k, f in {"dev1": dev1, "sel1": sel1, "accA": accA, "sel2": sel2, "accB": accB}.items()}
def all_tasks():
    out = []
    for f in SPLITS.values(): out += f()
    return out
def validate(ts):
    ids = [t["id"] for t in ts]; assert len(ids) == len(set(ids)) == 17, ids
    for t in ts:
        cids = [c["id"] for c in t["checks"]]; assert len(cids) == len(set(cids)), t["id"]
        for c in t["checks"]: assert c["dim"] in ("functional", "interaction", "error_states", "keyboard", "accessibility", "responsive", "text"), c
if __name__ == "__main__":
    ts = all_tasks(); validate(ts)
    json.dump({"version": "aq007-tasks/1", "tasks": ts}, open(sys.argv[1], "w"), indent=1, sort_keys=True)
    print(len(ts), "tasks", sum(len(t["checks"]) for t in ts), "checks")
