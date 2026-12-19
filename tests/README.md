# Local acceptance tests

```sh
python3 -B -m unittest discover -s tests -v
```

The test files use fictional books in temporary directories, actual subprocesses
and only loopback HTTP. They do not read a live workbook or fetch prices.
Browser tests are optional unless requested explicitly:

```sh
CRB_CHROMIUM=/path/to/chromium CRB_REQUIRE_BROWSER=1 \
  python3 -B -m unittest discover -s tests -v
```

They require a previously installed Playwright Python package and Chromium. To
test the stdlib server with a different Python while keeping Playwright on the
test interpreter, set `CRB_SERVER_PYTHON=python3.13`. Browser tests do not send
requests outside their one local server. A browser installation is not an app
runtime dependency.
