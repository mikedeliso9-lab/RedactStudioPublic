# Security policy

RedactStudio is built to keep faces covered and private data out of saved files. A problem in either is a security
problem, and we want to hear about it.

## What counts as a security problem

- Anything that could reveal a redacted face: a redaction that can be reversed, a cover that misses part of the area,
  or a face that comes back in a saved copy or a preview.
- Hidden data (location, camera, dates, names, captions and similar) left in a saved file.
- Any network activity. RedactStudio must never connect to the internet or any other computer.
- Unsafe handling of project files or recovery copies, such as an unencrypted copy, a key stored in the open, or a
  file that can be read without the password.

Ordinary bugs (a button that does nothing, a wrong word, a layout problem) are not security problems. Please report
them as normal issues.

## How to report a problem

Please report security problems privately. Use GitHub's **Report a vulnerability** button on the repository's
**Security** tab (private vulnerability reporting). Do not open a public issue for a security problem.

Never attach photos or videos of real people. Describe the problem in words and, if you can, reproduce it with
synthetic media. `tools/make_test_media.py` makes suitable test files.

Include:

- the version of RedactStudio (see `version.py`),
- what you did, step by step,
- what you expected, and what happened instead.

Please keep the details private until the problem is fixed.

## Supported versions

Only the latest release is supported (`version.py` holds the current version number). Fixes are made for the latest
release only; please update before you report a problem that may already be fixed.
