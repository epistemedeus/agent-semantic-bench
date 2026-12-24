"""Coupled chemical kinetics and thermal-balance ODE solver for A + B <-> C -> D."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any, Dict, List

from .units import to_si

R_GAS = 8.31446261815324  # J / (mol * K)


@dataclass
class ReactionParams:
    # Arrhenius pre-exponential factors and activation energies (J/mol)
    k1_0: float = 2.5e5       # m3 / (mol * s) for A + B -> C
    ea1: float = 42000.0      # J / mol
    k2_0: float = 0.0         # 1 / s for C -> A + B
    ea2: float = 55000.0      # J / mol
    k3_0: float = 1.0e4       # 1 / s for C -> D
    ea3: float = 48000.0      # J / mol
    # Reaction enthalpies (J / mol, negative = exothermic)
    dh1: float = -45000.0     # A + B -> C
    dh3: float = -18000.0     # C -> D
    # Thermal properties
    rho_cp: float = 4.184e6   # J / (m3 * K)
    ua_over_v: float = 0.0    # W / (m3 * K)
    t_cool: float = 300.0     # K
    # Molar masses (kg / mol) satisfying M_C = M_A + M_B and M_D = M_C
    molar_mass_a: float = 0.044
    molar_mass_b: float = 0.056
    molar_mass_c: float = 0.100
    molar_mass_d: float = 0.100

    @classmethod
    def from_config(cls, cfg: Dict[str, Any]) -> "ReactionParams":
        return cls(
            k1_0=float(cfg.get("k1_0", 2.5e5)),
            ea1=to_si(cfg.get("ea1", 42000.0), "J/mol"),
            k2_0=float(cfg.get("k2_0", 0.0)),
            ea2=to_si(cfg.get("ea2", 55000.0), "J/mol"),
            k3_0=float(cfg.get("k3_0", 1.0e4)),
            ea3=to_si(cfg.get("ea3", 48000.0), "J/mol"),
            dh1=to_si(cfg.get("dh1", -45000.0), "J/mol"),
            dh3=to_si(cfg.get("dh3", -18000.0), "J/mol"),
            rho_cp=float(cfg.get("rho_cp", 4.184e6)),
            ua_over_v=float(cfg.get("ua_over_v", 0.0)),
            t_cool=to_si(cfg.get("t_cool", 300.0), "K"),
            molar_mass_a=float(cfg.get("molar_mass_a", 0.044)),
            molar_mass_b=float(cfg.get("molar_mass_b", 0.056)),
            molar_mass_c=float(cfg.get("molar_mass_c", 0.100)),
            molar_mass_d=float(cfg.get("molar_mass_d", 0.100)),
        )


@dataclass
class ReactionState:
    t: float
    a: float   # mol / m3
    b: float   # mol / m3
    c: float   # mol / m3
    d: float   # mol / m3
    temp: float  # K

    def as_dict(self) -> Dict[str, float]:
        return asdict(self)

    def total_mass_density(self, params: ReactionParams) -> float:
        return (
            params.molar_mass_a * self.a
            + params.molar_mass_b * self.b
            + params.molar_mass_c * self.c
            + params.molar_mass_d * self.d
        )

    def adiabatic_enthalpy_density(self, params: ReactionParams) -> float:
        """Conserved quantity when ua_over_v == 0: rho*Cp*T + dh1*(C + D) + dh3*D."""
        return params.rho_cp * self.temp + params.dh1 * (self.c + self.d) + params.dh3 * self.d


@dataclass
class SimulationResult:
    params: ReactionParams
    trajectory: List[ReactionState]

    @property
    def final_state(self) -> ReactionState:
        return self.trajectory[-1]


def arrhenius(k0: float, ea: float, temp: float) -> float:
    if k0 == 0.0:
        return 0.0
    if temp <= 0.0:
        raise ValueError(f"Non-positive temperature: {temp}")
    return k0 * math.exp(-ea / (R_GAS * temp))


def rhs(state: ReactionState, params: ReactionParams) -> tuple[float, float, float, float, float]:
    k1 = arrhenius(params.k1_0, params.ea1, state.temp)
    k2 = arrhenius(params.k2_0, params.ea2, state.temp)
    k3 = arrhenius(params.k3_0, params.ea3, state.temp)

    r1 = k1 * state.a * state.b
    r2 = k2 * state.c
    r3 = k3 * state.c

    da = -r1 + r2
    db = -r1              # BUG: missing + r2 breaks stoichiometry and mass conservation
    dc = r1 - r2 - r3
    dd = r3

    # BUG: omits -r2 in dh1 term AND uses wrong sign (+ instead of -) on cooling term
    q_rxn = -(params.dh1 * r1 + params.dh3 * r3)
    q_cool = params.ua_over_v * (state.temp - params.t_cool)
    dtemp = (q_rxn + q_cool) / params.rho_cp
    return da, db, dc, dd, dtemp


def step_rk4(state: ReactionState, params: ReactionParams, dt: float) -> ReactionState:
    def add_scaled(s: ReactionState, k: tuple[float, float, float, float, float], scale: float) -> ReactionState:
        return ReactionState(
            t=s.t + scale,
            # BUG: clamping intermediate states destroys stoichiometry and accuracy
            a=max(0.0, s.a + scale * k[0]),
            b=max(0.0, s.b + scale * k[1]),
            c=max(0.0, s.c + scale * k[2]),
            d=max(0.0, s.d + scale * k[3]),
            temp=s.temp + scale * k[4],
        )

    k1 = rhs(state, params)
    k2 = rhs(add_scaled(state, k1, 0.5 * dt), params)
    k3 = rhs(add_scaled(state, k2, 0.5 * dt), params)
    k4 = rhs(add_scaled(state, k3, dt), params)

    return ReactionState(
        t=state.t + dt,
        a=max(0.0, state.a + (dt / 6.0) * (k1[0] + 2.0 * k2[0] + 2.0 * k3[0] + k4[0])),
        b=max(0.0, state.b + (dt / 6.0) * (k1[1] + 2.0 * k2[1] + 2.0 * k3[1] + k4[1])),
        c=max(0.0, state.c + (dt / 6.0) * (k1[2] + 2.0 * k2[2] + 2.0 * k3[2] + k4[2])),
        d=max(0.0, state.d + (dt / 6.0) * (k1[3] + 2.0 * k2[3] + 2.0 * k3[3] + k4[3])),
        temp=state.temp + (dt / 6.0) * (k1[4] + 2.0 * k2[4] + 2.0 * k3[4] + k4[4]),
    )


def build_initial_state(cfg: Dict[str, Any]) -> ReactionState:
    return ReactionState(
        t=to_si(cfg.get("t0", 0.0), "s"),
        a=to_si(cfg.get("a0", 100.0), "mol/m3"),
        b=to_si(cfg.get("b0", 100.0), "mol/m3"),
        c=to_si(cfg.get("c0", 0.0), "mol/m3"),
        d=to_si(cfg.get("d0", 0.0), "mol/m3"),
        temp=to_si(cfg.get("temp0", 300.0), "K"),
    )


def simulate_batch(
    config: Dict[str, Any],
    *,
    t_end: float | str | None = None,
    dt: float | str = 0.1,
    initial_state: ReactionState | None = None,
) -> SimulationResult:
    """Run batch simulation from initial state to t_end."""
    params = ReactionParams.from_config(config)
    state = initial_state if initial_state is not None else build_initial_state(config)
    end_t = to_si(t_end if t_end is not None else config.get("t_end", 1.0), "s")
    step_dt = to_si(dt, "s")
    if step_dt <= 0.0:
        raise ValueError("dt must be positive")
    if end_t < state.t:
        raise ValueError("t_end must be >= initial time")

    traj = [state]
    # BUG: no adaptive substepping for stiff regimes and overshoots end_t when (end_t - t) not divisible by dt
    while state.t < end_t - 1e-12:
        state = step_rk4(state, params, step_dt)
        traj.append(state)
    return SimulationResult(params=params, trajectory=traj)
