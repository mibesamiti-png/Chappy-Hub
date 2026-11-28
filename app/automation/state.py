from enum import Enum, auto

class AutomationState(Enum):
    IDLE = auto()
    WAITING_RESPONSE = auto()
    WAITING_STABLE = auto()
    SENDING = auto()
    COOLDOWN = auto()
    PAUSED = auto()
    FINISHED = auto()
    STOPPED = auto()
    ERROR = auto()
