def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    p = commands.add_parser('report')
    p.add_argument('--config', type=Path, default=Path(os.getenv('CREDENTIALS_DIRECTORY', str(CONFIG.parent))) / 'presence.json')
    p.add_argument('--service-state-file', type=Path)
    p.add_argument('--allow-loopback-http', action='store_true', help='isolated local tests only; never permits public HTTP')
    commands.add_parser('probe')
    p = commands.add_parser('uplinks', help='Local inspection only, not transport acceptance')
    p.add_argument('--expect', action='append', default=[], metavar='INTERFACE')
    p = commands.add_parser('install')
    p.add_argument('--origin', required=True); p.add_argument('--ticket')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--replace', action='store_true')
    mode.add_argument('--restore-node', metavar='NODE_UID')
    p.add_argument('--restore-code-stdin', action='store_true',
                   help='root-only recovery: read the eight-digit short code and LF from private stdin')
    for role in DEFAULT_UNITS: p.add_argument('--' + role + '-unit')
    p = commands.add_parser('upgrade')
    p.add_argument('--origin', required=True)
    p.add_argument('--expected-node-uid', required=True)
    p.add_argument('--sha256', required=True)
    commands.add_parser('repair'); commands.add_parser('remove')
    commands.add_parser('check-update'); commands.add_parser('enable-updates')
    commands.add_parser('recover-interrupted')
    args = parser.parse_args()
    try:
        if args.action == 'report':
            report(load_config(args.config, args.allow_loopback_http), args.allow_loopback_http, args.service_state_file)
        elif args.action == 'probe': probe()
        elif args.action == 'uplinks': return uplink_notice(args.expect)
        else:
            result = mutate(args)
            if args.action == 'recover-interrupted':
                return result
            if args.action not in ('remove', 'check-update', 'enable-updates'):
                uplink_notice(stream=sys.stderr)
        return 0
    except ClientError as error:
        print('GF_ERROR ' + str(error), file=sys.stderr)
        return 255 if args.action == 'recover-interrupted' else 1
    except (OSError, ValueError, subprocess.TimeoutExpired):
        print('GF_ERROR LOCAL_OPERATION_FAILED; CHECK_CONFIG_THEN_REPAIR_OR_REISSUE_SAME_NODE', file=sys.stderr)
        return 255 if args.action == 'recover-interrupted' else 1
    except KeyboardInterrupt:
        print('GF_ERROR INTERRUPTED; DO_NOT_BLINDLY_REPEAT_CLAIM', file=sys.stderr); return 130

if __name__ == '__main__':
    sys.exit(main())
