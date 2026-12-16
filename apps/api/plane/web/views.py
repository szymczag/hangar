# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json
import logging
import time

from django.core.cache import cache
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from plane.utils.ip_address import budget_address_key, get_client_ip
from plane.utils import json_depth
from plane.utils.log_redaction import MAX_PARSE_DEPTH


def health_check(request):
    return JsonResponse({"status": "OK"})


def robots_txt(request):
    return HttpResponse("User-agent: *\nDisallow: /", content_type="text/plain")


# Content-Security-Policy violation reports, sent by browsers while the
# frontends run the policy in report-only mode (HANGAR_CSP_REPORT_ONLY with
# HANGAR_CSP_REPORT_URI=/api/csp-report/). Anyone can post here, so the body is
# size-capped, only the fields that identify the violation are logged, and a
# client gets a bounded number of log lines per minute.
CSP_REPORT_MAX_BYTES = 16 * 1024
CSP_REPORT_PER_MINUTE = 30
CSP_REPORT_FIELDS = (
    "document-uri",
    "effective-directive",
    "violated-directive",
    "blocked-uri",
    "disposition",
    "source-file",
    "line-number",
    "column-number",
    # For Trusted Types the sample names the sink ("Element innerHTML|<p>…"),
    # which is what docs/trusted-types-plan.md needs from these reports.
    "script-sample",
)

csp_logger = logging.getLogger("plane.security.csp")


@csrf_exempt
@require_POST
def csp_report(request):
    if int(request.META.get("CONTENT_LENGTH") or 0) > CSP_REPORT_MAX_BYTES:
        return HttpResponse(status=413)

    # Fork (see FORK.md rows 226, 227): per client address, read as the request
    # log reads it, and keyed as a budget: an IPv6 client by its
    # THROTTLE_IPV6_PREFIX network. Behind a proxy REMOTE_ADDR made this one cap
    # for everyone. Not the throttle key: with NUM_PROXIES unset that is the
    # whole header, which a client could vary to lift the cap; here an
    # unreadable address only folds reports into the peer's bucket, which drops
    # log lines, never adds them.
    client = budget_address_key(get_client_ip(request)) or "unknown"
    bucket = f"csp-report:{client}:{int(time.time() // 60)}"
    # add() counts the first report of the minute; incr() every later one.
    if not cache.add(bucket, 1, timeout=60) and cache.incr(bucket) > CSP_REPORT_PER_MINUTE:
        return HttpResponse(status=204)

    body = request.body[:CSP_REPORT_MAX_BYTES] or b"{}"
    # Fork (see FORK.md row 248): a report is two levels deep. Deeper nesting
    # is refused before parsing: the C decoder recurses on the thread's stack,
    # which overflows (and kills the process) before Python's recursion limit
    # is reached. json_depth.loads decodes the bytes once and checks and
    # parses that same text (JSONTooDeepError is a ValueError).
    try:
        report = json_depth.loads(body, MAX_PARSE_DEPTH).get("csp-report", {})
    except (ValueError, AttributeError):
        return HttpResponse(status=400)
    if not isinstance(report, dict):
        return HttpResponse(status=400)

    fields = {field: str(report.get(field, ""))[:512] for field in CSP_REPORT_FIELDS}
    # The fields go into the message as well as `extra`: a formatter that does
    # not print extras (plain text, or none configured) would otherwise log a
    # violation with nothing that says what was violated.
    csp_logger.warning(
        "Content-Security-Policy violation %s",
        json.dumps({key: value for key, value in fields.items() if value}, sort_keys=True),
        extra={"csp_report": fields},
    )
    return HttpResponse(status=204)
