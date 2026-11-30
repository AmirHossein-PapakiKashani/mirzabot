from aiogram.fsm.state import State, StatesGroup


class PurchaseFlow(StatesGroup):
    choosing_category = State()
    choosing_product = State()
    choosing_location = State()
    entering_username = State()
    confirming_order = State()


class WalletFlow(StatesGroup):
    choosing_method = State()
    entering_amount = State()
    awaiting_receipt = State()


class SupportFlow(StatesGroup):
    choosing_department = State()
    writing_message = State()
    awaiting_attachment = State()


class AdminFlow(StatesGroup):
    searching_user = State()
    editing_balance = State()
    awaiting_receipt_decision = State()
