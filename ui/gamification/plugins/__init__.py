"""Built-in opt-in gamification plugins."""

from gamification.plugins.cortex_range import CortexRangePlugin
from gamification.plugins.cortex_recon import CortexReconPlugin
from gamification.plugins.neuro_runner import NeuroRunnerPlugin
from gamification.plugins.null_plugin import NullGamificationPlugin
from gamification.plugins.synapse_deck import SynapseDeckPlugin

__all__ = [
    "CortexRangePlugin",
    "CortexReconPlugin",
    "NeuroRunnerPlugin",
    "NullGamificationPlugin",
    "SynapseDeckPlugin",
]
