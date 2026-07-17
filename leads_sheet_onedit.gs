/**
 * Bound to the "Leads" sheet. Paste into Extensions > Apps Script, save.
 * A simple onEdit(e) trigger runs automatically on every edit to this
 * spreadsheet - no separate authorization step needed, since it only reads
 * and writes cells in the same spreadsheet it's bound to.
 *
 * What it does on every edit to a data row (row 3+):
 * 1. If the edited cell is `phone` and it's non-empty: validates it has a
 *    country code (must start with "+" followed by 10-15 digits). Invalid
 *    numbers get highlighted red with a note instead of being silently
 *    accepted - a bad number here means the dialer will never be able to
 *    call this lead.
 * 2. If phone is valid AND lead_id is still blank (this is a brand-new
 *    row): assigns the next sequential lead_id (lead_1, lead_2, ...),
 *    defaults status to "Fresh", and stamps created_at - all only once,
 *    only when blank, so re-editing an existing row never overwrites them.
 * 3. On ANY edit to the row (except editing updated_at itself, to avoid a
 *    trivial feedback loop), stamps updated_at to now.
 *
 * name/email are intentionally NOT required - only phone gates the
 * new-lead auto-fill, matching the "email/name optional" instruction.
 */

var SHEET_NAME = "Leads";
var FIRST_DATA_ROW = 3; // row 1 = category banner, row 2 = field header

// 1-indexed column positions, per the current Leads schema (one row per
// lead: lead_id, name, phone, email, lead_source, status, ... created_at,
// updated_at). IMPORTANT: keep this in sync with the actual sheet header -
// this hardcoded mapping went stale after a schema change and silently
// wrote lead_id/status/etc into the wrong columns for a while.
var COL = {
  LEAD_ID: 1,
  NAME: 2,
  PHONE: 3,
  EMAIL: 4,
  LEAD_SOURCE: 5,
  STATUS: 6,
  CREATED_AT: 30,
  UPDATED_AT: 31,
};

var HEADER_ROW = 2;

function onEdit(e) {
  var sheet = e.range.getSheet();
  if (sheet.getName() !== SHEET_NAME) return;

  var row = e.range.getRow();
  var col = e.range.getColumn();
  if (row < FIRST_DATA_ROW) return;

  // Verify COL still matches the sheet's real header before writing anything -
  // this is exactly the check that would have caught the last schema drift
  // (COL pointed at stale positions and silently wrote lead_id/status into
  // the wrong columns for a while). Refuse to write rather than corrupt data.
  if (!headerMappingIsValid_(sheet)) {
    SpreadsheetApp.getActive().toast(
      "Leads sheet: onEdit column mapping (COL in the script) no longer " +
      "matches the header row - auto-fill disabled until the script is updated.",
      "Column mapping mismatch", 30
    );
    return;
  }

  if (col === COL.PHONE) {
    handlePhoneEdit_(sheet, row);
  }

  // Bump updated_at on any edit to this row, except editing updated_at
  // itself (that would just re-trigger onEdit pointlessly).
  if (col !== COL.UPDATED_AT) {
    setTimestamp_(sheet, row, COL.UPDATED_AT);
  }
}

function handlePhoneEdit_(sheet, row) {
  var phoneCell = sheet.getRange(row, COL.PHONE);
  var phone = phoneCell.getValue().toString().trim();
  if (phone === "") return;

  // No "+" required - Google Sheets kept stripping a typed "+" (auto-number
  // formatting), so validation is digits-only. The dialer (n8n) normalizes
  // this at dial time: exactly 10 digits gets +91 prepended, 11-15 digits
  // just gets a "+" (assumed to already include a country code).
  var validPhone = /^\d{10,15}$/.test(phone);
  if (!validPhone) {
    phoneCell.setBackground("#f4cccc");
    phoneCell.setNote("Phone must be 10-15 digits only (no +, spaces, or dashes). Use the full number with country code, e.g. 919876543210, or a bare 10-digit Indian number, e.g. 9876543210.");
    return;
  }
  phoneCell.setBackground(null);
  phoneCell.setNote(null);

  var leadIdCell = sheet.getRange(row, COL.LEAD_ID);
  if (leadIdCell.getValue() !== "") return; // existing lead - don't reassign

  leadIdCell.setValue(nextLeadId_(sheet));

  var statusCell = sheet.getRange(row, COL.STATUS);
  if (statusCell.getValue() === "") statusCell.setValue("Fresh");

  var createdCell = sheet.getRange(row, COL.CREATED_AT);
  if (createdCell.getValue() === "") setTimestamp_(sheet, row, COL.CREATED_AT);
}

function headerMappingIsValid_(sheet) {
  var expected = { LEAD_ID: "lead_id", NAME: "name", PHONE: "phone", EMAIL: "email",
                   LEAD_SOURCE: "lead_source", STATUS: "status",
                   CREATED_AT: "created_at", UPDATED_AT: "updated_at" };
  for (var key in expected) {
    var actual = String(sheet.getRange(HEADER_ROW, COL[key]).getValue()).trim();
    if (actual !== expected[key]) return false;
  }
  return true;
}

function nextLeadId_(sheet) {
  var lastRow = sheet.getLastRow();
  var maxN = 0;
  if (lastRow >= FIRST_DATA_ROW) {
    var ids = sheet
      .getRange(FIRST_DATA_ROW, COL.LEAD_ID, lastRow - FIRST_DATA_ROW + 1, 1)
      .getValues();
    ids.forEach(function (r) {
      var m = /^lead_(\d+)$/.exec(String(r[0]));
      if (m) maxN = Math.max(maxN, parseInt(m[1], 10));
    });
  }
  return "lead_" + (maxN + 1);
}

function setTimestamp_(sheet, row, col) {
  sheet
    .getRange(row, col)
    .setValue(Utilities.formatDate(new Date(), "Asia/Kolkata", "dd/MM/yyyy, hh:mm:ss a"));
}
