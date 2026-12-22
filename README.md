# lang-tts-proxy

OpenAI-compatible TTS proxy for Unsloth Studio. A decision model (e.g. `d1-omni-2b-FLM`) detects
the text's language (via Lemonade `/v1/routing/validate`), then the TTS model and voice configured
for that language speak it. Lemonade's own `collection.router` can't do this: it never routes
`audio/speech` requests.

## Config

Write a JSON file like this and point `CONFIG` at it (there is no default config):

```json
{
  "url": "http://127.0.0.1:13305/v1",
  "decision": { "model": "d1-omni-2b-FLM" },
  "languages": {
    "english": { "model": "kokoro-v1", "voice": "af_bella" },
    "french":  { "url": "http://127.0.0.1:8002/v1", "model": "kokoro", "voice": "ff_siwis" }
  }
}
```

- `url`: the default OpenAI-compatible base URL (including `/v1`) for every model. A model's own
  `url` overrides it for that model.
- `decision`: the systemone model that picks the language. Its URL must point to a Lemonade
  server (the proxy uses Lemonade's `/routing/validate`).
- `languages`: the keys are the choices offered to the decision model. Each one sets the TTS
  `model` used for that language, plus optional `voice` and `url`. Without a `voice`, the
  request has no voice and the model uses its default. Any OpenAI-compatible `/audio/speech`
  server works.
- The first language is the fallback. The file is re-read on every request, so edits apply
  immediately.

Kokoro voices: first letter = language (`a` US English, `b` UK English, `e` Spanish, `f` French,
`h` Hindi, `i` Italian, `j` Japanese, `p` Portuguese, `z` Mandarin), second = `f`emale / `m`ale.

## WAV output

When a client asks for `response_format: "wav"`, float WAV from the TTS server (Kokoro returns
32-bit float) is converted to 16-bit PCM WAV. Unsloth Studio's Audio page reads WAV with Python's
`wave` module, which only accepts integer PCM. Other formats are passed through unchanged.

## Run

```sh
CONFIG=/path/to/config.json python3 server.py    # optional: PORT (9095)
```

Unsloth Studio → custom OpenAI-compatible connection: base URL `http://127.0.0.1:9095/v1`,
any API key, model `lang-tts`, voice `auto`.

## NixOS

```nix
# flake inputs
lang-tts-proxy = {
  url = "github:luckyone89/lang-tts-proxy";
  inputs.nixpkgs.follows = "nixpkgs";
};

# a NixOS module
imports = [ inputs.lang-tts-proxy.nixosModules.default ];
services.lang-tts-proxy = {
  enable = true;
  port = 9095;                                          # default
  url = "http://127.0.0.1:13305/v1";                    # default url for every model (optional if each sets its own)
  decision.model = "d1-omni-2b-FLM";                    # required; decision.url overrides `url`
  fallback = "english";                                 # required; must be one of `languages`
  languages = {                                         # required
    english = { model = "kokoro-v1"; voice = "af_bella"; };
    french = { url = "http://127.0.0.1:8002/v1"; model = "kokoro"; voice = "ff_siwis"; };
    german.model = "kokoro-v1";                         # no voice: the model's default voice
  };
};
```

Runs as the `lang-tts-proxy` systemd service (sandboxed user, starts after `lemond.service`).
Run `nix flake update lang-tts-proxy` in your system flake to pick up new commits.
Logs: `journalctl -u lang-tts-proxy -f`.
