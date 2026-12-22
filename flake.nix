{
  description = "Language-aware TTS proxy for Unsloth Studio (Lemonade d1-omni + kokoro)";

  inputs.nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      forAll = nixpkgs.lib.genAttrs [ "x86_64-linux" "aarch64-linux" ];
    in
    {
      packages = forAll (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          default = pkgs.stdenvNoCC.mkDerivation {
            pname = "lang-tts-proxy";
            version = "1.0";
            src = ./.;
            nativeBuildInputs = [ pkgs.makeWrapper ];
            installPhase = ''
              install -Dm644 -t $out/share/lang-tts-proxy server.py
              makeWrapper ${pkgs.python3}/bin/python3 $out/bin/lang-tts-proxy \
                --add-flags $out/share/lang-tts-proxy/server.py
            '';
            meta.mainProgram = "lang-tts-proxy";
          };
        }
      );

      nixosModules.default =
        {
          config,
          lib,
          pkgs,
          ...
        }:
        let
          cfg = config.services.lang-tts-proxy;
          # Unset per-model urls are left out so the proxy falls back to the top-level url.
          toJSON = v: builtins.toJSON (lib.filterAttrs (_: x: x != null) v);
          # Nix attrsets are unordered, so write the languages by hand to put the fallback first.
          names = [ cfg.fallback ] ++ lib.remove cfg.fallback (lib.attrNames cfg.languages);
          languagesJSON =
            "{" + lib.concatMapStringsSep "," (n: "${builtins.toJSON n}:${toJSON cfg.languages.${n}}") names + "}";
          configFile = pkgs.writeText "lang-tts-proxy.json" ''
            {"url":${builtins.toJSON cfg.url},"decision":${toJSON cfg.decision},"languages":${languagesJSON}}
          '';
          urlOption = lib.mkOption {
            type = lib.types.nullOr lib.types.str;
            default = null;
            description = "OpenAI-compatible base URL (including /v1) serving this model; overrides the top-level `url`.";
          };
        in
        {
          options.services.lang-tts-proxy = {
            enable = lib.mkEnableOption "the language-aware TTS proxy";
            package = lib.mkOption {
              type = lib.types.package;
              default = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
            };
            port = lib.mkOption {
              type = lib.types.port;
              default = 9095;
            };
            url = lib.mkOption {
              type = lib.types.nullOr lib.types.str;
              default = null;
              description = "Default OpenAI-compatible base URL (including /v1) for every model without its own `url`.";
            };
            decision = {
              url = urlOption // {
                description = "Base URL (including /v1) of the Lemonade server running the decision model; overrides the top-level `url`.";
              };
              model = lib.mkOption {
                type = lib.types.str;
                description = "Lemonade systemone model that picks the language among `languages`.";
              };
            };
            languages = lib.mkOption {
              type = lib.types.attrsOf (
                lib.types.submodule {
                  options = {
                    url = urlOption;
                    model = lib.mkOption {
                      type = lib.types.str;
                      description = "TTS model used for this language.";
                    };
                    voice = lib.mkOption {
                      type = lib.types.nullOr lib.types.str;
                      default = null;
                      description = "Voice of `model` used for this language; null uses the model's default voice.";
                    };
                  };
                }
              );
              description = "Language name (offered to the decision model) -> TTS model, and optional url and voice.";
              example = {
                english = {
                  model = "kokoro-v1";
                  voice = "af_bella";
                };
                french = {
                  url = "http://127.0.0.1:8002/v1";
                  model = "kokoro";
                  voice = "ff_siwis";
                };
              };
            };
            fallback = lib.mkOption {
              type = lib.types.str;
              description = "Language whose model and voice are used when detection fails or matches nothing.";
            };
          };

          config = lib.mkIf cfg.enable {
            assertions = [
              {
                assertion = cfg.languages ? ${cfg.fallback};
                message = "services.lang-tts-proxy.fallback (${cfg.fallback}) must be a key of languages";
              }
            ]
            ++ lib.mapAttrsToList (name: m: {
              assertion = cfg.url != null || m.url != null;
              message = "services.lang-tts-proxy: ${name} has no url; set ${name}.url or the top-level url";
            }) ({ decision = cfg.decision; } // lib.mapAttrs' (n: lib.nameValuePair "languages.${n}") cfg.languages);
            systemd.services.lang-tts-proxy = {
              description = "Language-aware TTS proxy for Lemonade";
              wantedBy = [ "multi-user.target" ];
              wants = [ "lemond.service" ];
              after = [ "network.target" "lemond.service" ];
              environment = {
                PORT = toString cfg.port;
                CONFIG = "${configFile}";
                PYTHONUNBUFFERED = "1";
              };
              serviceConfig = {
                ExecStart = lib.getExe cfg.package;
                DynamicUser = true;
                Restart = "on-failure";
              };
            };
          };
        };
    };
}
