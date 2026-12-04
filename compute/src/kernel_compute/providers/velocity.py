"""Velocity's MAX cluster uses the same SSH/Slurm protocol as Waterloo DataSci."""

from kernel_compute.models import VelocityConfig
from kernel_compute.providers.waterloo_datasci import WaterlooProvider


class VelocityProvider(WaterlooProvider):
    id = "velocity"
    name = "Velocity MAX AI Server"

    def __init__(self, config: VelocityConfig):
        super().__init__(config)
