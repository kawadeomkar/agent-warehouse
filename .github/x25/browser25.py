"""X25's macOS half: the person's browser, given a page by `open` (or `xdg-open`): browser25.py <page>. Claude's page is
approved by going where it redirects, as claude.ai does, with a made-up code and the page's own state; any other page
is only looked at. It reaches nothing but this computer's loopback."""

import http.client
import sys
import time
import urllib.parse as u

query = u.parse_qs(u.urlsplit(sys.argv[1]).query)
if "redirect_uri" in query:
    time.sleep(1)
    back = u.urlsplit(query["redirect_uri"][0])
    c = http.client.HTTPConnection("localhost", back.port, timeout=20)
    c.request("GET", back.path + "?" + u.urlencode({"code": "x25-code", "state": query["state"][0]}))
    print("callback", c.getresponse().status)
else:
    print("looked at", sys.argv[1].split("?")[0])
