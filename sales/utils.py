from financial.models import Account, Transaction, DailyShift
from django.utils import timezone
from decimal import Decimal
import logging

logger = logging.getLogger(__name__)

def get_active_shift():
    """
    Returns the currently open shift, or None if no shift is open.
    Does NOT auto-create a shift.
    """
    return DailyShift.objects.filter(is_closed=False).last()


def get_or_create_active_shift(user):
    """
    Returns the currently open shift.
    If no shift is open, automatically opens a new one for `user`.
    This is called on every POS transaction so that cashiers don't need
    to manually open a shift before making a sale.
    """
    shift = DailyShift.objects.filter(is_closed=False).last()
    if shift:
        return shift, False  # (shift, created)

    # Auto-open a new shift
    shift = DailyShift.objects.create(
        employee=user,
        start_balance=0,
    )
    logger.info(f"Auto-opened shift #{shift.id} for user '{user.username}' on POS transaction.")
    return shift, True  # (shift, created)

def record_sale_transaction(order, user):
    """
    Creates financial transactions for a newly created order.
    Handles split payments (Cash, Wallet, InstaPay) by creating separate transactions.
    Auto-opens a shift if none is currently active.
    """
    try:
        # Get active shift — auto-create one if none is open
        current_shift, shift_created = get_or_create_active_shift(user)
        if shift_created:
            logger.info(f"Shift #{current_shift.id} was auto-created for Order #{order.id}")

        # Define payment components to check
        # (Amount, Account Type, Default Name)
        payments = [
            (order.cash_paid, 'CASH_DRAWER', 'درج الكاشير'),
            (order.wallet_paid, 'VODAFONE_CASH', 'محفظة فودافون كاش'),
            (order.instapay_paid, 'INSTAPAY', 'إنستا باي'),
        ]

        # Fallback: If split payment fields are 0 (Legacy or direct payment where only received_amount is set)
        total_split = sum([p[0] for p in payments if p[0]])
        
        # FIX: We only trigger fallback if split payments are 0 AND there is actually a received amount.
        # Previously, this used 'order.total_amount', which caused unpaid invoices (cost 300, paid 0)
        # to be recorded as fully paid transactions.
        if total_split == 0 and order.received_amount > 0:
            pm = str(order.payment_method).lower()
            amount_to_record = order.received_amount # USE THIS, NOT TOTAL_AMOUNT

            if 'visa' in pm or 'bank' in pm:
                payments = [(amount_to_record, 'BANK', 'حساب البنك')]
            elif 'vodafone' in pm or 'wallet' in pm:
                payments = [(amount_to_record, 'VODAFONE_CASH', 'محفظة فودافون كاش')]
            elif 'insta' in pm:
                payments = [(amount_to_record, 'INSTAPAY', 'إنستا باي')]
            else:
                payments = [(amount_to_record, 'CASH_DRAWER', 'درج الكاشير')]

        # Process each payment component
        for amount, acc_type, acc_name in payments:
            if amount and amount > 0:
                # 1. Find Account safely
                account = Account.objects.filter(account_type=acc_type).first()
                
                # If not found, create it
                if not account:
                    account = Account.objects.create(
                        name=acc_name,
                        account_type=acc_type,
                        balance=0.00,
                        is_active=True
                    )

                # 2. Create Transaction (Logic in models.py will update Account balance via F expression)
                Transaction.objects.create(
                    shift=current_shift,
                    account=account,
                    transaction_type='SALE',
                    amount=amount,
                    description=f"مبيعات أوردر رقم #{order.id}",
                    created_by=user
                )
                print(f"SUCCESS: Recorded {amount} to {account.name} ({acc_type})")

    except Exception as e:
        print(f"CRITICAL ERROR recording financial transaction for Order {order.id}: {e}")
        logger.error(f"Failed to record financial transaction: {e}")
def reverse_order_financials(order, user, reason=""):
    """
    Reverses all financial transactions linked to an order.
    Creates new transactions with type REFUND to balance the books.
    """
    try:
        from financial.models import Account, Transaction
        current_shift = get_active_shift()
        
        reversals = [
            (order.cash_paid, 'CASH_DRAWER', 'درج الكاشير'),
            (order.wallet_paid, 'VODAFONE_CASH', 'محفظة فودافون كاش'),
            (order.instapay_paid, 'INSTAPAY', 'إنستا باي'),
        ]
        
        for amount, acc_type, acc_name in reversals:
            if amount and amount > 0:
                account = Account.objects.filter(account_type=acc_type).first()
                if not account:
                     account = Account.objects.create(name=acc_name, account_type=acc_type, balance=0, is_active=True)
                
                Transaction.objects.create(
                    shift=current_shift,
                    account=account,
                    transaction_type='REFUND',
                    amount=amount,
                    description=f"إلغاء أوردر رقم #{order.id} - السبب: {reason}",
                    created_by=user
                )
        return True
    except Exception as e:
        logger.error(f"Failed to reverse financials for Order {order.id}: {e}")
        return False
