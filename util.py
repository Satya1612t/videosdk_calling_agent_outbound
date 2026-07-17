# util.py - lead-lookup helpers used to build the per-call opening
# instructions: fetch this call's SIP record from VideoSDK, look the callee's
# phone number up in the Google Sheets "Leads" tab, and format the result
# into a short context string.
import base64
import json
import logging
import os

import aiohttp


async def fetch_call_info(room_id: str) -> dict | None:
    """Look up this call's SIP record (to/from numbers) by roomId. Returns
    the first matching call, or None on no-match/error.

    This runs synchronously before the greeting - a slow/failed lookup here
    delays the agent speaking. Timeout kept short (2s, down from an original
    5s) after a live call showed an 8-second silent gap: the call-info API
    isn't always queryable immediately after answer, and the old 5s timeout
    let that turn into 5+ seconds of dead air before the greeting even
    started generating.
    """
    try:
        async with aiohttp.ClientSession() as http:
            async with http.get(
                "https://api.videosdk.live/v2/sip/call",
                headers={"Authorization": os.getenv("VIDEOSDK_AUTH_TOKEN")},
                params={"roomId": room_id},
                timeout=aiohttp.ClientTimeout(total=2),
            ) as resp:
                data = await resp.json()
                calls = data.get("data", [])
                return calls[0] if calls else None
    except Exception as e:
        logging.warning(f"Failed to fetch call info for room {room_id}: {e}")
        return None


async def lookup_lead_by_phone(phone: str) -> dict | None:
    """Find a row in the Leads sheet matching `phone`, keyed by header name.
    Returns None on no-match or error - callers fall back to the generic
    (no-name) opening prompt in that case."""
    sheet_id = os.getenv("GOOGLE_SHEET_ID")
    sheet_name = os.getenv("GOOGLE_SHEET_NAME", "Leads")
    b64 = os.getenv("GOOGLE_SERVICE_ACCOUNT_B64")
    if not (sheet_id and b64):
        return None

    digits = "".join(ch for ch in phone if ch.isdigit())

    try:
        from google.oauth2 import service_account
        import google.auth.transport.requests

        creds = service_account.Credentials.from_service_account_info(
            json.loads(base64.b64decode(b64)),
            scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
        )
        creds.refresh(google.auth.transport.requests.Request())

        async with aiohttp.ClientSession() as http:
            async with http.get(
                # Range extended from A1:Z1000 (26 cols) to A2:AD1000 (30 cols) -
                # the merged one-row-per-call schema runs through column AD
                # (anthropicIsExact, totalCostUsd, totalCostInr, created_at all
                # sit past Z and were being silently truncated). Starts at row
                # 2, not row 1: row 1 is now a merged category-label banner
                # (UNIQUE INFO / META DATA / IMPORTANT INFO / COSTING) above
                # the real field header in row 2.
                f"https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}/values/{sheet_name}!A2:AD1000",
                headers={"Authorization": f"Bearer {creds.token}"},
                # Shortened from 5s to 2s for the same reason as
                # fetch_call_info above - this also runs before the greeting.
                timeout=aiohttp.ClientTimeout(total=2),
            ) as resp:
                result = await resp.json()
    except Exception as e:
        logging.warning(f"Leads sheet lookup failed for {phone}: {e}")
        return None

    rows = result.get("values", [])
    if not rows:
        return None
    header, *data_rows = rows
    try:
        phone_col = header.index("phone")
    except ValueError:
        return None

    # Match on the last 10 digits rather than full-string equality - VideoSDK
    # gives phone numbers with a country code (e.g. "+919669428739") while
    # the sheet stores local numbers without one ("9669428739"). Comparing
    # full digit strings never matched at all; this was a real bug that made
    # every lookup silently fail (no error - just always "no lead found").
    #
    # The sheet is now one row per call (see costing.py / the merged Leads
    # schema) - a phone number can legitimately appear on several rows, one
    # per past call. Take the LAST match (rows are appended in call order),
    # so we get this lead's most recent state, not their first-ever call.
    match = None
    for row in data_rows:
        if phone_col < len(row) and row[phone_col][-10:] == digits[-10:]:
            match = row
    if match is None:
        return None
    return {header[i]: match[i] for i in range(len(match)) if i < len(header)}


def build_lead_context(lead: dict) -> str | None:
    """Turn a Leads-sheet row into a short free-text summary (lead source,
    remarks) for the outbound opening instructions.

    Kept deliberately generic - the Leads sheet is a domain-agnostic base
    schema (lead_id, name, phone, email, lead_source, status,
    interest_score, remarks, dialer-control fields, last-call summary
    fields), not tied to any specific business. Any business-specific detail
    (property info, product interest, etc.) is expected to live in
    `remarks` rather than dedicated columns.
    """
    parts = []
    if lead.get("lead_source"):
        parts.append(f"came in via {lead['lead_source']}")
    if lead.get("remarks"):
        parts.append(lead["remarks"])
    return ", ".join(parts) if parts else None
