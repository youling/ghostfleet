"""Short-lived Linux entry point. Resolve a single generation before importing."""
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import reporter

# Release-owned settings, independent of per-site service names and credentials.
HEARTBEAT_POLICY = {'revision': 1, 'timeout_seconds': 45}


def main(action):
    if action == 'version':
        import json
        print(json.dumps(dict(bundle=(HERE / 'VERSION').read_text(encoding='ascii').strip(),
                              reporter=reporter.VERSION), sort_keys=True))
        return
    if action == 'probe':
        reporter.probe()
        return
    if action == 'check':
        reporter.load_config(reporter.CONFIG)
        print('GF_CONFIG_OK', HERE.name)
        return
    if action == 'policy':
        import json
        print(json.dumps(HEARTBEAT_POLICY, sort_keys=True))
        return
    if action == 'report':
        if os.environ.get('GF_HEARTBEAT_REVISION') != str(HEARTBEAT_POLICY['revision']):
            raise ValueError()
        credential = Path(os.environ['CREDENTIALS_DIRECTORY']) / 'presence.json'
        reporter.report(reporter.load_config(credential), service_state_file=reporter.SERVICE_SNAPSHOT)
        return
    raise ValueError()


if __name__ == '__main__':
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError, KeyError, TypeError, reporter.ClientError):
        sys.exit('GF_COMPONENT_NOT_READY')
