"""Model registry: every collection's storage policy in one map.

Adding a model = one file here defining its CollectionPolicy, then one line
below. routers/collections.py looks policies up by collection name and never
hard-codes them.
"""

from .accounts import Accounts
from .apsettings import ApSettings
from .approvals import Approvals
from .assets import Assets
from .attendance import Attendance
from .attendance_regs import AttendanceRegs
from .bankstmt import BankStmt
from .base import CollectionPolicy
from .buyers import Buyers
from .candidates import Candidates
from .chemlib import ChemLib
from .claims import Claims
from .coa import Coa
from .compliance import Compliance
from .contacts import Contacts
from .costings import Costings
from .cpfiles import CpFiles
from .devices import Devices
from .employees import Employees
from .experiments import Experiments
from .facilities import Facilities
from .forwards import Forwards
from .hedgeset import HedgeSet
from .hrsettings import HrSettings
from .intel import Intel
from .invoices import Invoices
from .jobs import Jobs
from .journals import Journals
from .leads import Leads
from .leaves import Leaves
from .ledger import Ledger
from .markets import Markets
from .news import News
from .orders import Orders
from .orgunits import OrgUnits
from .payreq import PayReq
from .payruns import Payruns
from .payslips import Payslips
from .plants import Plants
from .pricelog import PriceLog
from .products import Products
from .projects import Projects
from .pxsettings import PxSettings
from .reconday import ReconDay
from .reconm import ReconM
from .reconq import ReconQ
from .reviews import Reviews
from .roles import Roles
from .rmprices import RmPrices
from .samples import Samples
from .settings import Settings
from .tasks import Tasks
from .tradedata import TradeData
from .treds import Treds
from .users import Users
from .visits import Visits
from .vsettings import VSettings
from .watchlist import Watchlist
from .work import Work

REGISTRY: dict[str, CollectionPolicy] = {
    policy.name: policy
    for policy in (
        Accounts(), ApSettings(), Approvals(), Assets(), Attendance(), AttendanceRegs(), BankStmt(), Buyers(), Candidates(), ChemLib(),
        Claims(), Coa(), Compliance(), Contacts(), Costings(), CpFiles(), Devices(), Employees(), Experiments(),
        Facilities(), Forwards(), HedgeSet(), HrSettings(), Intel(), Invoices(), Jobs(),
        Journals(), Leads(), Leaves(), Ledger(), Markets(), News(), Orders(), OrgUnits(),
        PayReq(), Payruns(), Payslips(), Plants(), PriceLog(), Products(), Projects(), PxSettings(), ReconDay(),
        ReconM(), ReconQ(), Reviews(), Roles(), RmPrices(),
        Samples(), Settings(), Tasks(), TradeData(), Treds(), Users(), Visits(), VSettings(), Watchlist(),
        Work(),
    )
}
