"""
backfill_analysis_bullets.py — fill simulation_layers.analysis_bullets for layers
generated before sql/098 (SIMULATION_PAGE_V2_PLAN.md section 5).

No model call: each layer's bullets are the first sentences of its existing
ai_narrative, cleaned the same way the page cleans them (length cap, banned
earnings phrases dropped). New generations and refines store the model's own
headline and bullets; this only gives older layers a stored value. Layers that
already have bullets are never touched.

Dry run by default: it prints what it would write and changes nothing.

    python backfill_analysis_bullets.py                 # dry run, every layer
    python backfill_analysis_bullets.py --limit 20      # dry run, first 20
    python backfill_analysis_bullets.py --apply         # write

Run sql/098_simulation_page_v2.sql first. Environment: use the app's virtualenv
python so the cPanel app's environment variables load. Do not create a .env.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--apply', action='store_true', help='write the bullets (default: dry run)')
    ap.add_argument('--limit', type=int, default=0, help='at most this many layers')
    args = ap.parse_args(argv)

    from app import create_app
    app = create_app()
    with app.app_context():
        from app.extensions import db
        from app.models.simulation import SimulationLayer
        from app.services import layer_summary, sim_page_config

        count = int(sim_page_config.get('sp_bullets_count'))
        q = SimulationLayer.query.filter(SimulationLayer._analysis_bullets.is_(None)).order_by(
            SimulationLayer.created_at.asc())
        if args.limit > 0:
            q = q.limit(args.limit)

        filled = skipped = 0
        for layer in q.all():
            summary = layer_summary.from_narrative(layer.ai_narrative, count)
            if not summary:
                skipped += 1
                print('skip  %s L%s  (no usable narrative)' % (layer.simulation_id, layer.layer_number))
                continue
            filled += 1
            print('%s  %s L%s  %s' % ('write' if args.apply else 'would', layer.simulation_id,
                                      layer.layer_number, ' | '.join(summary['bullets'])[:160]))
            if args.apply:
                layer.analysis = summary
        if args.apply:
            db.session.commit()
        print('%s: %d layer(s) %s, %d skipped.' % ('Applied' if args.apply else 'Dry run', filled,
                                                   'written' if args.apply else 'to write', skipped))
    return 0


if __name__ == '__main__':
    sys.exit(main())
