"""Infer lineup roles conservatively from the current operator catalog.

An operator may be both a stacker and a finisher. A combat trait alone does
not prove the operator deals terminal damage (it can describe a healer/buffer).
"""
from __future__ import annotations

import re


_LAYER_GAIN = re.compile(r"(?:使.{0,45}叠加|(?:盟约|所属盟约|临时|固定)?层数\s*\+|转化.{0,20}临时层数.{0,20}固定层数)")
_SELF_ATTACK_SCALING = re.compile(r"(?:本干员|自身)(?!及周围).{0,18}(?:攻击力|攻击速度)\s*\+|基础攻击力\s*\+")
_DAMAGE_SKILL = re.compile(r"(?:造成|伤害|攻击变为|攻击对|额外攻击|攻击力\+|每秒受到)")
_INDIRECT_STACK = re.compile(r"触发.{0,20}[“\"]?获得时|特质与其相同")
_SUPPORT = re.compile(r"脆弱|停顿|回复.{0,25}友方|治疗|周围.{0,20}干员.{0,15}(?:攻击力|攻击速度|技力)|友方.{0,25}(?:攻击力|攻击速度|技力)")


def infer_lineup_roles(members: list[str], game) -> tuple[list[str], list[str]]:
    """Return (stacker IDs, finisher IDs) in roster order without duplicates.

    Finisher is a *trait-supported damage candidate*, not a proof of actual
    best endgame DPS. It requires an attack-scaling trait and damaging skill.
    """
    stackers: list[str] = []
    finishers: list[str] = []
    for cid in dict.fromkeys(members):
        op = game.operators[cid]
        trait = " ".join(filter(None, (op.trait_base, op.trait_elite)))
        if op.trait_type in {"持续叠加", "单次叠加"} or _LAYER_GAIN.search(trait) or _INDIRECT_STACK.search(trait):
            stackers.append(cid)
        if _SELF_ATTACK_SCALING.search(trait) and _DAMAGE_SKILL.search(op.skill_desc):
            finishers.append(cid)
    return stackers, finishers


def infer_support_roles(members: list[str], game) -> list[str]:
    """Identify support/benefit effects; independent of stacking and damage tags.

    This broad role does not assert a specific vulnerability percentage. The
    current catalog lacks Suzuran's second-talent description.
    """
    out = []
    for cid in dict.fromkeys(members):
        op = game.operators[cid]
        text = " ".join(filter(None, (op.trait_base, op.trait_elite, op.skill_desc)))
        if _SUPPORT.search(text):
            out.append(cid)
    return out
