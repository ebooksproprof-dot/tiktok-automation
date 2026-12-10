#!/usr/bin/env python3
"""Optional Buffer Free route; uses the existing queue, state and cloud workflow.

Official schema: https://developers.buffer.com/reference.html (2026-10-15).
Workflows default to Buffer; credentials and strict channel validation are required.
"""
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import tiktok_runner as common
import buffer_quota
from media_quality import validate
from visual_library import require_evidence

LOOKAHEAD_HOURS = 52  # Cover the existing four-video reserve before delayed crons.

POST_FIELDS = "id channelId status schedulingType dueAt sentAt externalLink"
CHANNEL_QUERY = """query($input: ChannelInput!) {
  channel(input: $input) { id name service organizationId externalLink
    isDisconnected isLocked isQueuePaused
    metadata { ... on TiktokMetadata { defaultToReminders } }
  }
}"""
CREATE_QUERY = """mutation($input: CreatePostInput!) {
  createPost(input: $input) { __typename
    ... on PostActionSuccess { post { """ + POST_FIELDS + """ } }
  }
}"""
DELETE_QUERY = """mutation($input: DeletePostInput!) {
  deletePost(input: $input) { __typename }
}"""


class Client:
    def __init__(self, state):
        self.token = os.getenv("BUFFER_API_KEY", "").strip()
        if not self.token:
            raise RuntimeError("BUFFER_API_KEY missing; add it as a GitHub Actions secret")
        self.state = state
        self.calls = 0

    def check_budget(self, required=1):
        buffer_quota.check(self.state, common.utc_now(), required, self.calls)

    def call(self, query, variables):
        self.check_budget()
        self.calls += 1
        buffer_quota.record_attempt(self.state, common.utc_now())
        common.save_json(common.STATE_PATH, self.state)
        request = urllib.request.Request("https://api.buffer.com", method="POST",
            data=json.dumps({"query": query, "variables": variables}).encode(),
            headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"})
        # Never retry a mutation here: a timeout can mean the post was created.
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                buffer_quota.record_headers(self.state, response.headers, common.utc_now())
                common.save_json(common.STATE_PATH, self.state)
                result = json.load(response)
        except urllib.error.HTTPError as exc:
            buffer_quota.record_error(self.state, exc.code, exc.headers, common.utc_now())
            common.save_json(common.STATE_PATH, self.state)
            raise RuntimeError(f"Buffer HTTP {exc.code}; body omitted; no automatic resubmission") from None
        except (urllib.error.URLError, TimeoutError, ValueError):
            buffer_quota.record_error(self.state, 503, {}, common.utc_now())
            common.save_json(common.STATE_PATH, self.state)
            raise RuntimeError("Buffer response unavailable; reconcile before any resubmission") from None
        if not isinstance(result, dict) or result.get("errors") or not isinstance(result.get("data"), dict):
            buffer_quota.record_error(self.state, 503, {}, common.utc_now())
            common.save_json(common.STATE_PATH, self.state)
            allowed = {'UNAUTHENTICATED', 'FORBIDDEN', 'BAD_USER_INPUT',
                       'GRAPHQL_VALIDATION_FAILED', 'NOT_FOUND', 'RATE_LIMITED',
                       'INTERNAL_SERVER_ERROR'}
            errors = result.get('errors') if isinstance(result, dict) else None
            codes = sorted({error.get('extensions', {}).get('code') for error in errors
                            if isinstance(error, dict) and isinstance(error.get('extensions'), dict)
                            and error['extensions'].get('code') in allowed}) if isinstance(errors, list) else []
            raise RuntimeError("Buffer GraphQL request failed; safe_codes=" + ','.join(codes)
                               + "; response body omitted")
        buffer_quota.record_success(self.state)
        common.save_json(common.STATE_PATH, self.state)
        return result["data"]


def check_channel(channel, channel_id):
    if (channel.get("id") != channel_id or channel.get("service") != "tiktok"
            or channel.get("name", "").removeprefix("@") != common.EXPECTED_USERNAME):
        raise ValueError("Buffer channel identity mismatch")
    if any(channel.get(k) is not False for k in ("isDisconnected", "isLocked", "isQueuePaused")):
        raise ValueError("Buffer channel disconnected, locked or paused")
    if (channel.get("metadata") or {}).get("defaultToReminders") is not False:
        raise ValueError("Configure automatic TikTok publishing in Buffer first")


def prepare(post, state, channel_id):
    quality = post.get("quality") or {}
    import archive
    if archive.is_archived(post):  # Owner decision 2026-12-10: archived is final, never sent.
        raise ValueError("ARCHIVED_EPISODE_NEVER_PUBLISHED")
    wan_trial = False
    if quality.get('wan104_licensed_profile') is True:
        from experimental81.wan104_policy import require_quality, is_trial, require_trial_available
        require_quality(quality)
        wan_trial = is_trial(post)
        if wan_trial:
            require_trial_available(post, common.load_json(common.QUEUE_PATH, {'posts': []}), state)
    if post.get("publication_provider") != "buffer":
        raise ValueError("Post not assigned to Buffer")
    if post.get('video_origin') == 'ai_only30':
        seconds = quality.get('ai_generated_seconds')
        sources = quality.get('licensed_sources') or []
        if (post.get('approval_scope') != 'owner_authorized_ai30_first_live_test_and_ongoing_automation'
                or seconds not in (15, 20, 25, 30)
                or abs(quality.get('duration', 0)-seconds) > .15
                or len(sources) != seconds//5
                or len({s.get('sha256') for s in sources}) != len(sources)
                or {s.get('sha256') for s in sources} != {s.get('sha256') for s in quality.get('visual_sources', [])}
                or post.get('quality', {}).get('machine_checks_only') is not True
                or post.get('ai_disclosure_required') is not True
                or not str(post.get('video_url', '')).startswith(
                     'https://github.com/ebooksproprof-dot/tiktok-automation/releases/download/media-')):
            raise ValueError('AI30_OWNER_CONSENT_AND_MEDIA_GUARD_REQUIRED')
        from experimental81.rights import require_clearance
        require_clearance(sources)
        if quality.get('commercial_license_clearance') is not True:
            raise ValueError('AI_COMMERCIAL_CLEARANCE_REQUIRED')
    consent = post.get('consented_at')
    try:
        consent_time = common.parse_time(consent) if isinstance(consent, str) and re.search(r'(Z|[+-]\d\d:\d\d)$', consent) else None
    except (ValueError, TypeError):
        consent_time = None
    if post.get('approved') is not True or not consent_time or consent_time > common.utc_now():
        raise ValueError('Explicit post approval and valid consent timestamp required')
    waived_ai_preview = (post.get('video_origin') == 'ai_only30'
                        and quality.get('owner_waived_preview') is True)
    if quality.get("technical_pass") is not True or (quality.get("editorial_approved") is not True and not waived_ai_preview):
        raise ValueError("Technical and editorial review required")
    from editorial_policy import require as require_editorial
    require_editorial(post, {}, state, exclude_id=post.get('id'))
    from visual_library import history
    previous_visuals = history({}, state)
    legacy = Path(__file__).with_name('visual_history.json')
    if legacy.exists():
        previous_visuals.append(json.loads(legacy.read_text()))
    require_evidence(post, previous_visuals)
    sha = quality.get("sha256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("Missing media fingerprint")
    if post.get("id") in state["posts"] or any(p.get("sha256") == sha for p in state["posts"].values()):
        raise ValueError("Media already submitted through a provider")
    from buffer_retry import existing_buffer_post
    existing = existing_buffer_post(post, state)
    if existing:  # Reuse the episode's Buffer post (reschedule it); never create a second one.
        raise ValueError("BUFFER_POST_ALREADY_EXISTS_FOR_EPISODE:" + existing)
    if post.get("public_url") or post.get("metricool_post_id"):
        raise ValueError("Post already submitted through Metricool")
    when = common.parse_time(post.get("scheduled_at"))
    now = common.utc_now()
    if not when or not now + timedelta(minutes=5) <= when <= now + timedelta(hours=LOOKAHEAD_HOURS):
        raise ValueError(f"Schedule must be 5 minutes to {LOOKAHEAD_HOURS} hours in the future")
    from mission14_policy import is_publication_slot
    if not is_publication_slot(when):  # Owner, 2026-12-10: only 19h/21h, never in the morning.
        raise ValueError("PUBLICATION_SLOT_MUST_BE_19H_OR_21H_SAO_PAULO")
    day = when.astimezone(ZoneInfo('America/Sao_Paulo')).date()
    reserved = set()
    for key, previous in state['posts'].items():
        if previous.get('status') == 'CANCELLED_EDITORIAL' and previous.get('buffer_status') == 'deleted':
            continue  # Exact future cancellation was verified by the existing API route.
        prior = previous.get('scheduled_at')
        if isinstance(prior, dict):
            raw = prior.get('dateTime')
            prior = common.parse_time(raw) if raw else None
            if prior and raw and not re.search(r'(Z|[+-]\d\d:\d\d)$', raw):
                prior = prior.replace(tzinfo=ZoneInfo(previous['scheduled_at'].get('timezone', 'America/Sao_Paulo')))
        else:
            prior = common.parse_time(prior)
        if prior and prior.astimezone(ZoneInfo('America/Sao_Paulo')).date() == day:
            reserved.add(key)
            if prior == when:
                raise ValueError('Publication slot already reserved')
    if len(reserved) >= 2:
        tests = set()
        if (post.get('approval_scope') == 'mission102_owner_authorized_automated_quality_and_license_checks'
                or quality.get('wan104_licensed_profile') is True):
            from daily_coverage import confirmed_live_tests
            tests = confirmed_live_tests(common.load_json(common.QUEUE_PATH, {'posts': []}), state, day)
        if len(reserved-tests) >= 2 and not wan_trial:
            raise ValueError('Daily maximum of two publication reservations reached')
    text = post.get("title", "").strip()
    if not text or len(text) > 2200 or len(re.findall(r"(?<!\w)#\w+", text)) > 5:
        raise ValueError("Caption exceeds TikTok limits or is empty")
    url = post.get("video_url", "")
    prefixes = ("https://ebooksproprof-dot.github.io/tiktok-automation/public/rendered/daily/",
                "https://raw.githubusercontent.com/ebooksproprof-dot/tiktok-automation/",
                "https://github.com/ebooksproprof-dot/tiktok-automation/releases/download/media-")
    if not url.startswith(prefixes) or not url.endswith(".mp4"):
        raise ValueError("Media must use the existing HTTPS repository hosting")
    return {"channelId": channel_id, "text": text, "schedulingType": "automatic",
            "mode": "customScheduled", "dueAt": when.isoformat(), "needsApproval": False,
            "saveToDraft": False, "aiAssisted": True,
            "metadata": {"tiktok": {"isAiGenerated": True}},
            "assets": [{"video": {"url": url}}]}


def verify_hosted(post):
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / "video.mp4"
        with urllib.request.urlopen(post["video_url"], timeout=45) as response, target.open("wb") as out:
            while chunk := response.read(1024 * 1024):
                out.write(chunk)
        if post.get('video_origin') == 'ai_only30':
            from experimental81.quality import validate as validate_ai, Policy
            actual = validate_ai(target, policy=Policy(target_seconds=post['quality']['ai_generated_seconds']))
        else:
            actual = validate(target, ai_only30=True) if post['quality'].get('mission') in ('14.0','15.0','16.0','flow-1') else validate(target)
        if actual["sha256"] != post["quality"]["sha256"]:
            raise ValueError("Hosted media differs from reviewed video")


def record_remote(entry, remote, channel_id):
    if remote.get("channelId") != channel_id or remote.get("id") != entry.get("buffer_post_id"):
        raise ValueError("Buffer post identity mismatch")
    entry.update(last_checked_at=common.iso_now(), buffer_status=remote.get("status"), publicly_verified=False)
    entry.pop('public_urls', None)
    entry.pop('publicly_available_post_id', None)
    if remote.get("schedulingType") != "automatic":
        entry["status"] = "BLOCKED_NOTIFICATION"
        return
    status = remote.get("status")
    url = remote.get("externalLink") or ""
    # Retain only public TikTok permalink shapes, never arbitrary URLs or query tokens.
    public_link = re.match(r"https://(?:www\.)?tiktok\.com/@[A-Za-z0-9_.]+/video/\d+(?=$|[?#])", url)
    entry['buffer_external_link'] = public_link.group(0) if public_link else None
    entry['buffer_sent_at_present'] = bool(remote.get('sentAt'))
    pattern = r"https://(?:www\.)?tiktok\.com/@" + re.escape(common.EXPECTED_USERNAME) + r"/video/(\d+)(?:\?.*)?"
    match = re.fullmatch(pattern, url)
    try:
        sent_at = common.parse_time(remote.get('sentAt'))
    except (ValueError, TypeError, AttributeError):
        sent_at = None
    valid_sent = sent_at is not None and sent_at <= common.utc_now() + timedelta(minutes=5)
    if valid_sent:
        entry['buffer_sent_at'] = sent_at.isoformat()
    else:
        entry.pop('buffer_sent_at', None)
    if status == "sent" and valid_sent and match:
        canonical_url = 'https://www.tiktok.com/@' + common.EXPECTED_USERNAME + '/video/' + match[1]
        entry.pop('evidence_pending_reason', None)
        entry.update(status="PUBLISH_COMPLETE", publicly_verified=True, public_urls=[canonical_url],
                     publicly_available_post_id=[match[1]],
                     verification_source="Buffer API sent + automatic + exact-account externalLink")
    elif status == "error":
        # Recorded with the provider message by the caller (buffer_retry.record_error);
        # the post is then rescheduled in place, never recreated.
        entry["status"] = "BUFFER_ERROR"
    elif status in ("scheduled", "sending"):
        entry["status"] = status.upper()
        scheduled = common.parse_time(entry.get("scheduled_at"))
        if scheduled is None:
            entry["status"] = "BLOCKED_SCHEDULE_MISSING"
        elif status == "scheduled" and common.parse_time(remote.get("dueAt")) != scheduled:
            entry["status"] = "BLOCKED_SCHEDULE_MISMATCH"
        elif scheduled < common.utc_now() - timedelta(hours=2):
            # Continue read-only reconciliation; never resubmit an overdue remote post.
            entry["status"] = "PUBLICATION_OVERDUE"
    else:
        entry["status"] = "AWAITING_PUBLIC_EVIDENCE"
        entry['evidence_pending_reason'] = ('PUBLIC_LINK_MISSING' if not url else
            'PUBLIC_LINK_FORMAT_OR_ACCOUNT_MISMATCH' if not match else
            'SENT_TIMESTAMP_MISSING_OR_INVALID' if not valid_sent else 'STATUS_NOT_SENT')
    if os.getenv('REQUIRE_PUBLIC_VERIFICATION') == 'true':
        from public_visibility import require
        require(entry)


def submit(client, post, state, channel_id):
    from mission14_policy import require_output
    payload = prepare(post, state, channel_id)
    require_output(post.get("quality", {}))
    from mission14_policy import require_schedule
    require_schedule(post, common.load_json(common.QUEUE_PATH, {"posts":[]}), state)
    verify_hosted(post)
    client.check_budget(required=2)  # Reserve create + read-back before durable intent.
    entry = dict(provider="buffer", status="SUBMISSION_UNKNOWN", submitted_at=common.iso_now(),
                 sha256=post["quality"]["sha256"], video_url=post["video_url"],
                 concept=post.get("concept"), script_sha256=post.get("script_sha256"),
                 script_lines=post.get('script_lines', []),
                 editorial=post.get('editorial') or __import__('editorial_policy').describe(post),
                 source_urls=post['quality'].get('source_urls', []),
                 visual_sources=post['quality'].get('visual_sources', []),
                 scheduled_at=post["scheduled_at"], publicly_verified=False,
                 recovery="Reconcile Buffer planner by timestamp, media and caption before retrying")
    state["posts"][post["id"]] = entry
    common.checkpoint(state)  # A failed durable checkpoint prevents the external write.
    result = client.call(CREATE_QUERY, {"input": payload})["createPost"]
    remote = result.get("post") or {}
    if result.get("__typename") != "PostActionSuccess" or not remote.get("id"):
        raise RuntimeError("Buffer did not return a post ID; reconcile; do not blindly retry")
    entry["buffer_post_id"] = remote["id"]
    common.checkpoint(state)
    # Read-back, not just the create response, confirms acceptance.
    fetched = client.call("query($input: PostInput!) { post(input: $input) { " + POST_FIELDS + " } }",
                          {"input": {"id": remote["id"]}})["post"]
    record_remote(entry, fetched, channel_id)
    common.checkpoint(state)



def pending_reconciliation(state):
    """Reuse confirmed scheduling until due; throttle unresolved readbacks across runs."""
    now = common.utc_now()
    pending = []
    for entry in state['posts'].values():
        if (entry.get('provider') != 'buffer' or not entry.get('buffer_post_id')
                or entry.get('publicly_verified') or entry.get('status') in ('FAILED', 'CANCELLED_EDITORIAL')):
            continue
        due = common.parse_time(entry.get('scheduled_at'))
        checked = common.parse_time(entry.get('last_reconcile_attempt_at') or entry.get('last_checked_at'))
        if entry.get('status') == 'SCHEDULED' and due and now < due:
            continue
        # The create/readback can happen shortly before dueAt. Permit the first
        # read after that boundary instead of delaying publication evidence for
        # thirty minutes merely because acceptance was recently checked.
        first_due_check = (entry.get('status') in ('SCHEDULED', 'SENDING')
                           and due and checked and checked < due <= now)
        if checked and now < checked + timedelta(minutes=30) and not first_due_check:
            continue
        pending.append(entry)
    return pending


def cancellable_editorial_rejections(queue, state):
    """Return exact future Buffer reservations superseded by editorial rejection."""
    now = common.utc_now()
    result = []
    for post in queue.get("posts", []):
        status = str(post.get("publishing_status") or "")
        quality = post.get("quality") or {}
        entry = state["posts"].get(post.get("id"))
        if (not status.startswith("EDITORIALLY_REJECTED")
                or quality.get("editorial_approved") is not False
                or post.get("approved") is not False
                or post.get("consented_at") is not None
                or not entry or entry.get("provider") != "buffer"
                or entry.get("status") not in ("SCHEDULED", "SENDING")
                or not entry.get("buffer_post_id")):
            continue
        due = common.parse_time(entry.get("scheduled_at"))
        if due and now + timedelta(minutes=2) < due:
            result.append((post, entry))
    return result


def main(check_only=False):
    state = common.load_json(common.STATE_PATH, {"posts": {}})
    state.setdefault("posts", {})
    submitted = blocked = 0
    try:
        max_new = int(os.getenv('MAX_NEW_POSTS_PER_RUN', '2'))
        if not 0 <= max_new <= 2:
            raise ValueError('MAX_NEW_POSTS_PER_RUN must be between 0 and 2')
        channel_id = os.getenv("BUFFER_CHANNEL_ID", "").strip()
        if not channel_id:
            client = Client(state)
            # Bootstrap without requesting or printing account emails or secrets.
            result = client.call("query { account { organizations { id } } }", {})
            orgs = result["account"]["organizations"]
            if len(orgs) != 1:
                raise RuntimeError("Configure BUFFER_CHANNEL_ID; account has multiple or no organizations")
            result = client.call("query($input: ChannelsInput!) { channels(input: $input) { id name service } }",
                                 {"input": {"organizationId": orgs[0]["id"]}})
            matches = [c for c in result["channels"] if c.get("service") == "tiktok"
                       and c.get("name", "").removeprefix("@") == common.EXPECTED_USERNAME]
            if len(matches) != 1:
                raise RuntimeError("Connect exactly the expected TikTok account to Buffer first")
            print("Set GitHub variable BUFFER_CHANNEL_ID=" + matches[0]["id"])
            return 2  # Discovery never enables publishing.
        queue = common.load_json(common.QUEUE_PATH, {"posts": []}) if not check_only else {"posts": []}
        pending = pending_reconciliation(state)
        cancellations = cancellable_editorial_rejections(queue, state) if not check_only else []
        from buffer_retry import retryable
        retries = retryable(state) if not check_only else []
        eligible = 0
        invalid = 0
        from flow_supersede import is_superseded
        for post in queue['posts']:
            if is_superseded(post, state):
                continue  # Never sent and replaced by a reprocessed episode: nothing to do.
            try:
                from mission14_policy import require_output
                require_output(post.get("quality", {}))
                prepare(post, state, channel_id)
                eligible += 1
            except (ValueError, KeyError) as exc:
                if post.get('publication_provider') == 'buffer' and post.get('id') not in state['posts']:
                    try:
                        due = common.parse_time(post.get('scheduled_at'))
                    except (ValueError, TypeError, AttributeError):
                        due = None
                    if due is None or due <= common.utc_now() + timedelta(hours=LOOKAHEAD_HOURS):
                        invalid += 1
                        print(f"::warning::{post.get('id', 'missing-id')}: {exc}")
                continue
        if not check_only and not pending and not eligible and not cancellations and not retries:
            print("Buffer: no due reconciliation or eligible submission; 0 API calls")
            blocked = invalid + unresolved_count(state)
            return 2 if blocked else 0
        client = Client(state)
        required = 5 if check_only else (bool(pending) + 2 * len(cancellations) + 4 * len(retries)
                                         + (2 + 2 * min(eligible, max_new) if eligible else 0))
        # Publishing reserves the full cycle; read-only reconciliation needs no channel query.
        client.check_budget(required=required)
        if check_only or eligible:
            channel = client.call(CHANNEL_QUERY, {"input": {"id": channel_id}})["channel"]
            check_channel(channel, channel_id)
            print("Buffer channel verified: @" + common.EXPECTED_USERNAME)
        if check_only:
            print("Read-only check complete; no publication attempted")
            return 0
        if len(pending) > 10:
            raise RuntimeError("Too many unresolved Buffer posts; reconcile before continuing")
        for post, entry in cancellations:
            post_id = entry["buffer_post_id"]
            remote = client.call(
                "query { post(input: {id: " + json.dumps(post_id) + "}) { " + POST_FIELDS + " } }", {}
            )["post"]
            expected_due = common.parse_time(entry.get("scheduled_at"))
            remote_due = common.parse_time(remote.get("dueAt"))
            if (remote.get("id") != post_id or remote.get("channelId") != channel_id
                    or remote.get("status") != "scheduled" or remote_due != expected_due):
                raise RuntimeError("Buffer cancellation identity, status or schedule mismatch")
            result = client.call(DELETE_QUERY, {"input": {"id": post_id}})["deletePost"]
            if result.get("__typename") != "DeletePostSuccess":
                raise RuntimeError("Buffer rejected editorial cancellation")
            entry.update(status="CANCELLED_EDITORIAL", buffer_status="deleted",
                         publicly_verified=False, last_checked_at=common.iso_now(),
                         recovery="Cancelled through Buffer API after exact id/channel/time reconciliation; do not resubmit.")
            common.save_json(common.STATE_PATH, state)
            print("Buffer editorial cancellation confirmed: " + post["id"])
        if pending:
            for entry in pending:
                entry['last_reconcile_attempt_at'] = common.iso_now()
            common.save_json(common.STATE_PATH, state)
            selections = [f'p{i}: post(input: {{id: {json.dumps(p["buffer_post_id"])}}}) {{ {POST_FIELDS} }}'
                          for i, p in enumerate(pending)]
            response = client.call("query { " + " ".join(selections) + " }", {})
            import buffer_retry
            keys = {id(e): k for k, e in state['posts'].items()}
            for i, entry in enumerate(pending):
                remote = response[f"p{i}"]
                was_error = entry.get('buffer_status') == 'error'
                if entry.get('status') == 'RETRY_UNKNOWN':
                    buffer_retry.finish(entry, remote, channel_id, record_remote)
                else:
                    record_remote(entry, remote, channel_id)
                if remote.get('status') == 'error' and not was_error:
                    buffer_retry.record_error(entry, buffer_retry.error_message(client, entry['buffer_post_id'], state),
                                              common.utc_now())
                elif entry.get('status') == 'BLOCKED_SCHEDULE_MISMATCH' and remote.get('status') == 'scheduled':
                    if buffer_retry.adopt_remote_schedule(entry, keys[id(entry)], common.parse_time(remote.get('dueAt')),
                                                          queue, state, common.utc_now()):
                        message = buffer_retry.error_message(client, entry['buffer_post_id'], state)
                        if message not in buffer_retry.UNAVAILABLE:
                            buffer_retry.note_external_retry(entry, message, common.utc_now())
            common.save_json(common.STATE_PATH, state)
        if not check_only:
            import buffer_retry
            for key in [k for k, e in state['posts'].items() if any(e is r for r in buffer_retry.retryable(state))]:
                post = next((p for p in queue['posts'] if p.get('id') == key), None)
                try:
                    outcome = buffer_retry.retry(client, state['posts'][key], post, queue, state, channel_id,
                                                 common.utc_now(), common.checkpoint, verify_hosted, record_remote)
                except buffer_quota.BudgetExceeded:
                    outcome = 'BUFFER_ERROR (quota cooldown; retried by the next run)'
                print(f"Buffer error handling for {key}: {outcome}")
                common.save_json(common.STATE_PATH, state)
        candidates = []
        for post in queue["posts"]:
            if post.get("publication_provider") != "buffer":
                continue
            if post.get("id") in state["posts"] or not post.get("id", "").startswith("casasem-") or is_superseded(post, state):
                continue
            when = common.parse_time(post.get("scheduled_at"))
            if when and when <= common.utc_now() + timedelta(hours=LOOKAHEAD_HOURS):
                try:
                    from mission14_policy import require_output
                    require_output(post.get("quality", {}))
                    prepare(post, state, channel_id)
                    candidates.append(post)
                except ValueError as exc:
                    blocked += 1
                    print(f"::warning::{post['id']}: {exc}")
        if candidates:
            result = client.call("""query($input: PostsInput!) { posts(input: $input) {
                edges { node { channelId } } pageInfo { hasNextPage }
            } }""", {"input": {"organizationId": channel["organizationId"],
                                 "filter": {"status": ["scheduled", "sending"]}}})["posts"]
            if result["pageInfo"]["hasNextPage"]:
                raise RuntimeError("Buffer queue truncated; cannot verify free queue capacity")
            occupied = sum(e["node"]["channelId"] == channel_id for e in result.get("edges") or [])
            for post in sorted(candidates, key=lambda p: p["scheduled_at"])[:min(max_new, max(0, 10 - occupied))]:
                submit(client, post, state, channel_id)
                submitted += 1
            blocked += max(0, min(max_new, len(candidates)) - submitted)
        blocked += unresolved_count(state)
        return 2 if blocked else 0
    finally:
        common.save_json(common.STATE_PATH, state)
        common.summary(state, blocked, submitted)


def unresolved_count(state):
    return sum(p.get('provider') == 'buffer' and not p.get('publicly_verified')
               and p.get('status') not in ('SCHEDULED', 'SENDING', 'CANCELLED_EDITORIAL')
               for p in state['posts'].values())


def confirm_post(post_id):
    """Explicit read-only reconciliation of ONE existing reservation.

    This operator check never calls createPost or resets a retry/cooldown. It
    bypasses only the routine 30-minute polling delay, retaining API budgets.
    Exit success requires actual public evidence, rather than scheduling.
    """
    state = common.load_json(common.STATE_PATH, {'posts': {}})
    try:
        entry = state.get('posts', {}).get(post_id)
        channel_id = os.getenv('BUFFER_CHANNEL_ID', '').strip()
        if (not entry or entry.get('provider') != 'buffer'
                or not entry.get('buffer_post_id') or not channel_id):
            raise ValueError('Existing Buffer reservation and channel required; no submission attempted')
        # An explicit operator verification must refresh the provider, even
        # when an earlier local snapshot says published. Routine runs still
        # skip verified posts and never create another reservation here.
        client = Client(state)
        remote = client.call('query($input: PostInput!) { post(input: $input) { ' +
                             POST_FIELDS + ' } }',
                             {'input': {'id': entry['buffer_post_id']}})['post']
        record_remote(entry, remote, channel_id)
        entry['last_reconcile_attempt_at'] = common.iso_now()
        print(json.dumps({'post_id': post_id, 'status': entry.get('status'),
                          'buffer_post_id': entry.get('buffer_post_id'),
                          'scheduled_at': entry.get('scheduled_at'),
                          'provider_sent_at': entry.get('buffer_sent_at'),
                          'publicly_verified': entry.get('publicly_verified', False),
                          'public_urls': entry.get('public_urls', [])}))
        return 0 if (entry.get('status') == 'PUBLISH_COMPLETE'
                     and entry.get('publicly_verified') is True
                     and entry.get('public_urls')) else 2
    finally:
        common.save_json(common.STATE_PATH, state)


if __name__ == "__main__":
    try:
        import argparse
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('--check', action='store_true')
        parser.add_argument('--confirm-post', help='Require published evidence for an existing post; never submits')
        args = parser.parse_args()
        raise SystemExit(confirm_post(args.confirm_post) if args.confirm_post else main(check_only=args.check))
    except Exception as exc:
        print(f"::error::{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
