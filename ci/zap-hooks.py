# Hooks for ZAP's full scan (ci/zap-full-scan.sh; zap-full-scan.py --hook).
#
# The page is built by script, so ZAP's spider finds little beyond /ui/ and its files. The API the page calls is the app's real surface,
# so it is imported from the app's own schema (tests/fixtures/openapi.json, kept in step with the app by test_openapi_snapshot.py) into
# the scan's tree, every path and method with example values, and the active scan attacks those too: the owner's every read and write,
# and on the public host the same requests, which the public view must refuse.
#
# The live event stream (/stream, server-sent events) never ends by design, so a spider or an attack on it would only wait out ZAP's
# timeout, one request at a time, and spend the gate's budget: it is left out of both. What it may send is the public view's business,
# tested in tests/test_public_view.py, and the load test holds streams open (ci/k6-load.js).
from urllib.parse import urlsplit

SCHEMA = "/zap/wrk/openapi.json"
NEVER_ENDS = r".*/stream(\?.*)?$"


def zap_started(zap, target):
    zap.spider.exclude_from_scan(NEVER_ENDS)
    zap.ascan.exclude_from_scan(NEVER_ENDS)
    origin = "{0.scheme}://{0.netloc}".format(urlsplit(target))
    zap.openapi.import_file(SCHEMA, origin)
