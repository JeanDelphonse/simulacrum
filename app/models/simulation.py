from datetime import datetime
from app.extensions import db
from utils.id_gen import generate_id
import json


class Simulation(db.Model):
    __tablename__ = 'simulations'

    STATUS_PENDING = 'pending'
    STATUS_PROCESSING = 'processing'
    STATUS_STREAMING = 'streaming'
    STATUS_COMPLETE = 'complete'
    STATUS_ERROR = 'error'
    STATUS_REFUNDED = 'refunded'

    LIFECYCLE_ACTIVE = 'active'
    LIFECYCLE_MAINTENANCE = 'maintenance'
    LIFECYCLE_DORMANT = 'dormant'

    id = db.Column(db.String(9), primary_key=True, default=generate_id)
    user_id = db.Column(db.String(9), db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    resume_id = db.Column(db.String(9), db.ForeignKey('resumes.id', ondelete='SET NULL'), nullable=True, index=True)
    name = db.Column(db.String(255), nullable=False)
    focus_hint = db.Column(db.Text, nullable=True)
    expertise_zone = db.Column(db.String(500), nullable=True)
    status = db.Column(db.String(20), nullable=False, default='pending')
    stripe_payment_intent_id = db.Column(db.String(255), nullable=True)
    stripe_charge_id = db.Column(db.String(255), nullable=True)
    amount_charged_cents = db.Column(db.Integer, nullable=True)        # actual amount paid
    base_price_at_purchase_cents = db.Column(db.Integer, nullable=True)  # base price at time of purchase
    discount_applied_percentage = db.Column(db.Integer, nullable=True, default=0)  # 0 = no discount
    prospect_tier = db.Column(db.Integer, nullable=False, default=1)               # 1=free/5, 2=10, 3=15
    prospect_tier_paid_cents = db.Column(db.Integer, nullable=False, default=0)    # cumulative paid for upgrades
    error_message = db.Column(db.Text, nullable=True)
    unlock_all_layers = db.Column(db.Boolean, nullable=False, default=False)
    lifecycle_phase = db.Column(db.String(15), nullable=False, default='active')
    # Agent Selector (SIM-PRD-AGENTSEL-001)
    _selected_agents = db.Column('selected_agents', db.Text, nullable=True)       # JSON list of action_types
    _agent_relevance_scores = db.Column('agent_relevance_scores', db.Text, nullable=True)  # JSON dict
    _agent_personalized_descriptions = db.Column('agent_personalized_descriptions', db.Text, nullable=True)  # JSON dict
    # Public share-ROI card (COMPLIANCE_PLAN D6): off until the owner shares it.
    roi_share_enabled = db.Column(db.Boolean, nullable=False, default=False)
    agent_selection_confirmed_at = db.Column(db.DateTime, nullable=True)
    # Calibration Layer (SIM-PRD-CAL-001) — resolved cohort keys, cached here so
    # one classification serves every calibrated field in the simulation.
    cohort_json = db.Column(db.JSON, nullable=True)
    cohort_resolved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    layers = db.relationship('SimulationLayer', backref='simulation', lazy='select',
                             cascade='all, delete-orphan', order_by='SimulationLayer.layer_number')
    collaborations = db.relationship('Collaboration', backref='simulation', lazy='dynamic',
                                     cascade='all, delete-orphan')
    activities = db.relationship('CollabActivity', backref='simulation', lazy='dynamic',
                                 cascade='all, delete-orphan')

    @property
    def selected_agents(self):
        if self._selected_agents:
            return json.loads(self._selected_agents)
        return []

    @selected_agents.setter
    def selected_agents(self, value):
        self._selected_agents = json.dumps(value) if value is not None else None

    @property
    def agent_relevance_scores(self):
        if self._agent_relevance_scores:
            return json.loads(self._agent_relevance_scores)
        return {}

    @agent_relevance_scores.setter
    def agent_relevance_scores(self, value):
        self._agent_relevance_scores = json.dumps(value) if value is not None else None

    @property
    def agent_personalized_descriptions(self):
        if self._agent_personalized_descriptions:
            return json.loads(self._agent_personalized_descriptions)
        return {}

    @agent_personalized_descriptions.setter
    def agent_personalized_descriptions(self, value):
        self._agent_personalized_descriptions = json.dumps(value) if value is not None else None

    def get_prospect_count(self) -> int:
        """Return the prospect count for this simulation based on its current tier."""
        from app.services.pricing_service import get_prospect_tier_config
        cfg = get_prospect_tier_config()
        return {1: cfg['tier1_count'], 2: cfg['tier2_count'], 3: cfg['tier3_count']}.get(
            self.prospect_tier or 1, cfg['tier1_count']
        )

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'expertise_zone': self.expertise_zone,
            'focus_hint': self.focus_hint,
            'status': self.status,
            'layers': [layer.to_dict() for layer in self.layers],
            'created_at': self.created_at.isoformat(),
        }

    def __repr__(self):
        return f'<Simulation {self.name} ({self.status})>'


class SimulationLayer(db.Model):
    __tablename__ = 'simulation_layers'

    LAYER_NAMES = {
        1: 'Active Income — 1:1 Time-for-Money',
        2: 'Leveraged Income — One-to-Many',
        3: 'Productized Income — Sell Once, Deliver Many',
        4: 'Recurring Income — After the Initial Build',
        5: 'Wealth Planning — Education and Planning',
    }

    id = db.Column(db.String(9), primary_key=True, default=generate_id)
    simulation_id = db.Column(db.String(9), db.ForeignKey('simulations.id', ondelete='CASCADE'),
                              nullable=False, index=True)
    layer_number = db.Column(db.Integer, nullable=False)
    layer_name = db.Column(db.String(255), nullable=False)
    income_type = db.Column(db.String(100), nullable=True)
    ai_narrative = db.Column(db.Text, nullable=True)
    priority_score = db.Column(db.Float, nullable=True)
    # Simulation page v2 (sql/098): {"headline", "bullets", "source"} as JSON.
    # Written at generation / refine / backfill only; read via .analysis.
    _analysis_bullets = db.Column('analysis_bullets', db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    @property
    def analysis(self) -> dict:
        """The stored summary, or {} when none (or unreadable)."""
        if not self._analysis_bullets:
            return {}
        try:
            data = json.loads(self._analysis_bullets)
        except (TypeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    @analysis.setter
    def analysis(self, value) -> None:
        self._analysis_bullets = json.dumps(value) if value else None

    # Relationships
    income_streams = db.relationship('IncomeStream', backref='layer', lazy='select',
                                     cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'layer_number': self.layer_number,
            'layer_name': self.layer_name,
            'income_type': self.income_type,
            'ai_narrative': self.ai_narrative,
            'priority_score': self.priority_score,
            'analysis_headline': self.analysis.get('headline') or '',
            'analysis_bullets': list(self.analysis.get('bullets') or []),
            'income_streams': [s.to_dict() for s in self.income_streams],
        }

    def __repr__(self):
        return f'<SimulationLayer L{self.layer_number}: {self.layer_name}>'


class IncomeStream(db.Model):
    __tablename__ = 'income_streams'

    id = db.Column(db.String(9), primary_key=True, default=generate_id)
    layer_id = db.Column(db.String(9), db.ForeignKey('simulation_layers.id', ondelete='CASCADE'),
                         nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=True)
    platform = db.Column(db.String(255), nullable=True)
    est_monthly_low = db.Column(db.Integer, nullable=True)   # in dollars
    est_monthly_high = db.Column(db.Integer, nullable=True)  # in dollars
    ai_reasoning = db.Column(db.Text, nullable=False)
    _deliverable_refs = db.Column('deliverable_refs', db.Text, nullable=True)  # JSON array
    automation_level = db.Column(db.String(50), nullable=True)  # low | medium | high | full
    launch_timeline_weeks = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    @property
    def deliverable_refs(self):
        if self._deliverable_refs:
            return json.loads(self._deliverable_refs)
        return []

    @deliverable_refs.setter
    def deliverable_refs(self, value):
        self._deliverable_refs = json.dumps(value) if value else None

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'description': self.description,
            'platform': self.platform,
            'est_monthly_low': self.est_monthly_low,
            'est_monthly_high': self.est_monthly_high,
            'ai_reasoning': self.ai_reasoning,
            'deliverable_refs': self.deliverable_refs,
            'automation_level': self.automation_level,
            'launch_timeline_weeks': self.launch_timeline_weeks,
        }

    def __repr__(self):
        return f'<IncomeStream {self.name}>'
