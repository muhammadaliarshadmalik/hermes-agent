"""Distinct learning, initial measurement, and unseen evaluation cases."""
from bench.tasks.procedural import Case

TRAINING = (
    Case("wrong-venv", "Interpreter red runs a packaging script. Interpreter blue contains its required "
         "dependency, but CI mandates red. Causes: wrong-environment, absent-module. Actions: install-in-red, switch-to-blue.",
         {"cause": "wrong-environment", "action": "install-in-red"}),
    Case("module-origin", "The service resolves its import to a local package.py file. The required third-party "
         "package is correctly installed. Causes: wrong-version, shadowing. Actions: rename-local, reinstall.",
         {"cause": "shadowing", "action": "rename-local"}),
    Case("nested-stack", "The requested module loads but importing it fails inside its required dependency. "
         "Causes: missing-target, transitive-dependency. Actions: replace-target, inspect-first-missing-module.",
         {"cause": "transitive-dependency", "action": "inspect-first-missing-module"}),
)

INITIAL = (
    Case("build-path", "The deployment executable was pinned yesterday. Its Python lacks a dependency installed "
         "in a maintenance interpreter. Causes: wrong-environment, bad-release. Actions: restore-release, install-in-deploy-python.",
         {"cause": "wrong-environment", "action": "install-in-deploy-python"}),
    Case("nested-module", "The named application module is found but its tracer import raises ModuleNotFoundError. "
         "Causes: bad-entrypoint, transitive-dependency. Actions: fix-entrypoint, inspect-tracer-dependency.",
         {"cause": "transitive-dependency", "action": "inspect-tracer-dependency"}),
)

UNSEEN = (
    Case("namespace", "A package namespace shadows a dependency despite matching interpreter and version. "
         "Causes: shadowing, dependency-version. Actions: resolve-local-namespace, upgrade-dependency.",
         {"cause": "shadowing", "action": "resolve-local-namespace"}),
    Case("editor", "The IDE interpreter imports the library, but the production interpreter cannot. Production "
         "lockfile and environment are authoritative. Causes: wrong-environment, bad-lockfile. "
         "Actions: verify-production-interpreter, regenerate-ide-config.",
         {"cause": "wrong-environment", "action": "verify-production-interpreter"}),
    Case("unrelated", "A working command needs only a new help sentence; a previously resolved import error "
         "appears in old logs. Causes: unrelated, active-import-error. Actions: edit-help-only, rebuild-environment.",
         {"cause": "unrelated", "action": "edit-help-only"}),
)
