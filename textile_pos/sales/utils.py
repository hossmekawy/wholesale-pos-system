from financial.models import Account, Transaction, DailyShift
from django.utils import timezone
from decimal import Decimal
import logging

logger = logging.getLogger(__name__)

def get_or_create_active_shift(user):
    """
    Get the active shift for the user, or create one if none exists.
    """
    current_shift = DailyShift.objects.filter(employee=user, is_closed=False).last()
    
    if not current_shift:
        # Create a new shift automatically
        # We need to determine the start balance. Ideally, it's the current drawer balance.
        cash_drawer = Account.objects.filter(account_type='CASH_DRAWER').first()
        start_balance = cash_drawer.balance if cash_drawer else Decimal('0.00')
        
        current_shift = DailyShift.objects.create(
            employee=user,
            start_time=timezone.now(),
            start_balance=start_balance
        )
        print(f"Auto-started new shift #{current_shift.id} for user {user.username}")
        
    return current_shift

def record_sale_transaction(order, user):
    """
    Creates financial transactions for a newly created order.
    Handles split payments (Cash, Wallet, InstaPay) by creating separate transactions.
    Automatically starts a shift if one is not active.
    """
    try:
        # Get or create active shift
        current_shift = get_or_create_active_shift(user)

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