"""Fabrication rule profiles: chosen by a person, applied with a record, checked.

Design rules belong to the project, and a project's fabricator decides them.
Changing them to make a check pass is the failure this repository exists to
prevent, so no tool here picks a profile or edits rules on its own:

- ``list`` -- the profiles in ``rule_profiles.json`` (e.g. ``high_bga``: through
  vias 0.4/0.2 mm for a 0.8 mm-pitch BGA escape; ``low_cost``: 0.35 mm smallest
  drill).  Each value carries its ``source`` (the fabricator's own number, a
  reference design's rule, or the owner's choice), the fabricator's published
  minimum ``fabricator_min`` where the recorded read states one, and
  ``confirmed``: true only when the value is at or above that published minimum.
  An unconfirmed value is an estimate until the fabricator confirms it.
- ``apply`` -- writes a profile's rules and default via into a project's
  ``.kicad_pro``; a rule the project already has stricter is kept (listed as
  ``kept_stricter``) -- applying a profile never relaxes a rule.  It refuses without ``--authorized-by`` and ``--date``, and
  writes ``<project>.rule-profile.json`` beside it: the profile, its hash, the
  person, the date, and the rules it replaced.
- ``check`` -- compares the project's rules with its recorded profile.  Exit 0
  when they match and every value is confirmed; 5 when a rule differs (a
  silent edit); 6 when they match but a value is still unconfirmed
  (``not_verified``, never a pass); 2 on a tooling failure.

Routing tools read via sizes from the project's rules.  When a BGA cannot
escape under them, that is a finding to report, not a reason to switch
profile.

CLI: ``python -m kicad_fusion.rules list | apply <project.kicad_pro> <profile>
--authorized-by NAME --date YYYY-MM-DD | check <project.kicad_pro>``.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

from . import schematic_defaults

PROFILES = Path(__file__).with_name('rule_profiles.json')
RULE_KEYS = ('min_through_hole_diameter', 'min_via_annular_width', 'min_via_diameter',
             'min_track_width', 'min_clearance', 'min_hole_clearance', 'min_hole_to_hole',
             'min_copper_edge_clearance')
EXIT_OK, EXIT_FINDINGS, EXIT_NOT_VERIFIED, EXIT_TOOLING = 0, 5, 6, 2


class RuleProfileError(ValueError):
    """A profile or project that cannot be used as asked."""


def load(path=PROFILES):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    for name, profile in data['profiles'].items():
        missing = set(RULE_KEYS) - set(profile['rules'])
        if missing:
            raise RuleProfileError('profile %s lacks %s' % (name, ', '.join(sorted(missing))))
    return data['profiles']


def profile_sha(profile):
    return hashlib.sha256(json.dumps(profile, sort_keys=True).encode('utf-8')).hexdigest()


def _record_path(project):
    return Path(project).with_suffix('.rule-profile.json')


def apply(project, name, authorized_by, date, profiles=None):
    """Write profile ``name`` into ``project`` and record who decided it."""
    if not str(authorized_by or '').strip():
        raise RuleProfileError('applying a rule profile needs --authorized-by: it is a '
                               'human decision')
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(date or '')):
        raise RuleProfileError('applying a rule profile needs --date YYYY-MM-DD')
    profiles = profiles or load()
    if name not in profiles:
        raise RuleProfileError('no rule profile %r; known: %s' % (name, ', '.join(sorted(profiles))))
    profile = profiles[name]
    project = Path(project)
    doc = json.loads(project.read_text(encoding='utf-8'))
    settings = doc.setdefault('board', {}).setdefault('design_settings', {})
    rules = settings.setdefault('rules', {})
    previous = {k: rules.get(k) for k in RULE_KEYS}
    # A profile states a fabricator's minimums; a project may be stricter on
    # purpose (an edge clearance for a housing, say).  Applying a profile
    # never lowers such a rule -- that would be relaxing it -- the stricter
    # value stays and is listed; loosening is a person's edit, not a tool's.
    kept = {}
    for k in RULE_KEYS:
        value = profile['rules'][k]['value']
        if previous[k] is not None and float(previous[k]) > value:
            kept[k] = {'project': previous[k], 'profile': value}
        else:
            rules[k] = value
    classes = doc.setdefault('net_settings', {}).setdefault('classes', [])
    default = next((c for c in classes if c.get('name') == 'Default'), None)
    if default is None:
        # A class this command creates is created whole: with the schematic
        # fields the engine writes, or its wires are plotted with no stroke.
        default = dict({'name': 'Default'}, **schematic_defaults.load()['values'])
        classes.insert(0, default)
    previous_via = {'diameter': default.get('via_diameter'), 'drill': default.get('via_drill')}
    default['via_diameter'] = profile['default_via']['diameter']
    default['via_drill'] = profile['default_via']['drill']
    project.write_text(json.dumps(doc, indent=2) + '\n', encoding='utf-8')
    record = {'schema_version': 1, 'profile': name, 'profile_sha256': profile_sha(profile),
              'authorized_by': str(authorized_by).strip(), 'date': date,
              'replaced': {'rules': previous, 'default_via': previous_via},
              'kept_stricter': kept,
              'unconfirmed': sorted(k for k in RULE_KEYS if not profile['rules'][k]['confirmed'])}
    _record_path(project).write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    return record


def check(project, profiles=None):
    """``(exit_code, report)`` -- the project's rules against its recorded profile."""
    project = Path(project)
    record_path = _record_path(project)
    if not record_path.is_file():
        return EXIT_NOT_VERIFIED, {'verdict': 'not_verified',
                                   'reason': 'no rule profile recorded for this project'}
    record = json.loads(record_path.read_text(encoding='utf-8'))
    profiles = profiles or load()
    profile = profiles.get(record['profile'])
    if profile is None:
        raise RuleProfileError('recorded profile %r is not known' % record['profile'])
    rules = json.loads(project.read_text(encoding='utf-8'))['board']['design_settings']['rules']
    kept = record.get('kept_stricter') or {}
    # a rule kept stricter at apply time must still be at least the profile's
    differ = {k: {'project': rules.get(k), 'profile': profile['rules'][k]['value']}
              for k in RULE_KEYS
              if rules.get(k) is None
              or (k in kept and float(rules[k]) != float(kept[k]['project']))
              or (k not in kept and abs(float(rules[k]) - profile['rules'][k]['value']) > 1e-9)}
    unconfirmed = sorted(k for k in RULE_KEYS if not profile['rules'][k]['confirmed'])
    report = {'profile': record['profile'], 'authorized_by': record['authorized_by'],
              'date': record['date'], 'profile_changed': profile_sha(profile) != record['profile_sha256'],
              'differ': differ, 'unconfirmed': unconfirmed}
    if differ or report['profile_changed']:
        report['verdict'] = 'mismatch'
        return EXIT_FINDINGS, report
    if unconfirmed:
        report['verdict'] = 'not_verified'
        return EXIT_NOT_VERIFIED, report
    report['verdict'] = 'match'
    return EXIT_OK, report


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv[:1] == ['list']:
            for name, p in load().items():
                rules = {k: p['rules'][k]['value'] for k in RULE_KEYS}
                todo = [k for k in RULE_KEYS if not p['rules'][k]['confirmed']]
                print(json.dumps({'profile': name, 'title': p['title'], 'rules': rules,
                                  'unconfirmed': todo}))
            return EXIT_OK
        if argv[:1] == ['apply'] and len(argv) >= 3:
            who = argv[argv.index('--authorized-by') + 1] if '--authorized-by' in argv else None
            date = argv[argv.index('--date') + 1] if '--date' in argv else None
            print(json.dumps(apply(argv[1], argv[2], who, date), indent=2))
            return EXIT_OK
        if argv[:1] == ['check'] and len(argv) >= 2:
            code, report = check(argv[1])
            print(json.dumps(report, indent=2))
            return code
    except (RuleProfileError, OSError, KeyError, ValueError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        return EXIT_TOOLING
    print(__doc__.strip().splitlines()[-2] + ' ' + __doc__.strip().splitlines()[-1], file=sys.stderr)
    return EXIT_TOOLING


if __name__ == '__main__':
    sys.exit(main())
