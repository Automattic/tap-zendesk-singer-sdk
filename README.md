# tap-zendesk

`tap-zendesk` is a Singer tap for Zendesk.

Built with the [Meltano Tap SDK](https://sdk.meltano.com) for Singer Taps.

<!--

Developer TODO: Update the below as needed to correctly describe the install procedure. For instance, if you do not have a PyPi repo, or if you want users to directly install from your git repo, you can modify this step as appropriate.

## Installation

Install from PyPi:

```bash
pipx install tap-zendesk
```

Install from GitHub:

```bash
pipx install git+https://github.com/ORG_NAME/tap-zendesk.git@main
```

-->

## Configuration

### Accepted Config Options

<!--
Developer TODO: Provide a list of config options accepted by the tap.

This section can be created by copy-pasting the CLI output from:

```
tap-zendesk --about --format=markdown
```
-->

A full list of supported settings and capabilities for this
tap is available by running:

```bash
tap-zendesk --about
```

### Configure using environment variables

This Singer tap will automatically import any environment variables within the working directory's
`.env` if the `--config=ENV` is provided, such that config values will be considered if a matching
environment variable is set either in the terminal context or in the `.env` file.

### Source Authentication and Authorization

The tap supports two ways to authenticate. Both need `subdomain` (the `SUBDOMAIN` in `SUBDOMAIN.zendesk.com`).

#### OAuth client credentials (recommended)

Set `client_id` and `client_secret`. The tap exchanges them for a short-lived access token at
`https://SUBDOMAIN.zendesk.com/oauth/tokens` and requests a new one shortly before the current one expires.
Nothing is written to disk and there is no refresh token to store.

| Setting | Default | Description |
|---|---|---|
| `client_id` | | Identifier of the Zendesk OAuth client |
| `client_secret` | | Secret of that client |
| `oauth_scope` | `read` | Scopes requested for the access token. `read` covers every endpoint the tap uses |
| `oauth_token_expires_in` | `3600` | Lifetime of each access token in seconds (Zendesk allows 300 to 172800) |

In Zendesk Admin Center (Apps and integrations > APIs > OAuth clients), create an OAuth client with client
kind **Confidential**. `client_id` is the client's **Identifier**, not its name or numeric id. The secret is
shown in full only when the client is created. The tap acts as the user who owns the client, so that user
needs read access to the data being synced.

#### Email and API token (legacy)

Set `email` and `api_token`. Zendesk is
[removing API tokens](https://support.zendesk.com/hc/en-us/articles/10851263566234-Announcing-the-removal-of-API-tokens-as-an-authentication-method-for-API-requests):
no new tokens can be created, and existing ones stop working on 2027-04-30.

#### Which one is used

- `client_id` and `client_secret` both set: OAuth, even if `email` and `api_token` are also set.
- Otherwise `email` and `api_token`.
- Neither pair complete: the tap stops with a configuration error.

This makes it possible to move an existing deployment to OAuth by adding the two OAuth settings, and to go back
by removing them.

## Usage

You can easily run `tap-zendesk` by itself or in a pipeline using [Meltano](https://meltano.com/).

### Executing the Tap Directly

```bash
tap-zendesk --version
tap-zendesk --help
tap-zendesk --config CONFIG --discover > ./catalog.json
```

## Developer Resources

Follow these instructions to contribute to this project.

### Initialize your Development Environment

```bash
pipx install poetry
poetry install
```

### Create and Run Tests

Create tests within the `tests` subfolder and
  then run:

```bash
poetry run pytest
```

You can also test the `tap-zendesk` CLI interface directly using `poetry run`:

```bash
poetry run tap-zendesk --help
```

### `constraints.txt` generation:

```bash
$ poetry self add poetry-plugin-export
$ poetry export --output constraints.txt --without-hashes
```

### Testing with [Meltano](https://www.meltano.com)

_**Note:** This tap will work in any Singer environment and does not require Meltano.
Examples here are for convenience and to streamline end-to-end orchestration scenarios._

<!--
Developer TODO:
Your project comes with a custom `meltano.yml` project file already created. Open the `meltano.yml` and follow any "TODO" items listed in
the file.
-->

Next, install Meltano (if you haven't already) and any needed plugins:

```bash
# Install meltano
pipx install meltano
# Initialize meltano within this directory
cd tap-zendesk
meltano install
```

Now you can test and orchestrate using Meltano:

```bash
# Test invocation:
meltano invoke tap-zendesk --version
# OR run a test `elt` pipeline:
meltano elt tap-zendesk target-jsonl
```

### SDK Dev Guide

See the [dev guide](https://sdk.meltano.com/en/latest/dev_guide.html) for more instructions on how to use the SDK to
develop your own taps and targets.
