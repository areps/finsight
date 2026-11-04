"""Import every model so metadata is complete (Alembic, tests)."""

from finsight.accounts.models import *  # noqa: F403
from finsight.assistant.models import *  # noqa: F403
from finsight.bnpl.models import *  # noqa: F403
from finsight.budgets.models import *  # noqa: F403
from finsight.cards.models import *  # noqa: F403
from finsight.cards.models_p4 import *  # noqa: F403
from finsight.commitments.models import *  # noqa: F403
from finsight.core.db import Base  # noqa: F401
from finsight.discovery.models import *  # noqa: F403
from finsight.forecast.models import *  # noqa: F403
from finsight.imports.models import *  # noqa: F403
from finsight.income.models import *  # noqa: F403
from finsight.instalments.models import *  # noqa: F403
from finsight.ledger.models import *  # noqa: F403
from finsight.loans.models import *  # noqa: F403
from finsight.relationships.models import *  # noqa: F403
from finsight.security.models import *  # noqa: F403
from finsight.settings.models import *  # noqa: F403
from finsight.spending.models import *  # noqa: F403
from finsight.statutory.models import *  # noqa: F403
from finsight.transactions.models import *  # noqa: F403
