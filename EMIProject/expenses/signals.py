from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import Expense
from core.services.whatsapp import WhatsAppService
from core.utils.budget_calculator import calculate_ideal_budget, calculate_actual_spending, get_budget_alerts
from core.models import Saving, Investment
from accounts.models import UserProfile
from django.contrib.auth import get_user_model
from django.conf import settings
from datetime import date

# Threshold for High Value Alert (Could be moved to UserProfile)
HIGH_VALUE_THRESHOLD = 5000

# Budget categories
NEEDS_CATEGORIES = ['BIL', 'TRA', 'EMI', 'FOO']
WANTS_CATEGORIES = ['ENT', 'OTH']

@receiver(post_save, sender=Expense)
def alert_expense_notifications(sender, instance, created, **kwargs):
    if not created:
        return  # Only check on new expenses
    
    User = get_user_model()
    # Find a user who has a profile with phone number
    target_user = User.objects.filter(profile__phone_number__isnull=False).first()
    
    if not target_user:
        return
    
    service = WhatsAppService()
    
    # Check for High Value Expense
    if instance.amount > HIGH_VALUE_THRESHOLD:
        service.send_alert(target_user, instance.title, instance.amount)
    
    # Check for Budget Overspending
    try:
        user_profile = target_user.profile
        monthly_income = float(user_profile.monthly_income)
        
        if monthly_income > 0:
            # Current month's data
            first_day = date.today().replace(day=1)
            
            # Calculate ideal and actual budgets
            ideal = calculate_ideal_budget(monthly_income)
            actual = calculate_actual_spending(
                Expense.objects,
                Saving.objects,
                Investment.objects,
                NEEDS_CATEGORIES,
                WANTS_CATEGORIES,
                first_day
            )
            
            # Check if this expense caused budget overspending
            category = instance.category
            if category in NEEDS_CATEGORIES:
                budget_category = 'needs'
            elif category in WANTS_CATEGORIES:
                budget_category = 'wants'
            else:
                return  # Not a tracked category
            
            # Recalculate actual after this expense
            actual[budget_category] += float(instance.amount)
            
            # Check if now over budget
            if actual[budget_category] > ideal[budget_category]:
                overspend_amount = actual[budget_category] - ideal[budget_category]
                overspend_percent = (overspend_amount / ideal[budget_category] * 100) if ideal[budget_category] > 0 else 0
                
                severity = 'warning' if overspend_percent < 20 else 'danger'
                
                msg = f"🚨 *Budget Alert*\n"
                msg += f"You've exceeded your {budget_category} budget!\n"
                msg += f"Current spending: ₹{actual[budget_category]:,.2f}\n"
                msg += f"Budget limit: ₹{ideal[budget_category]:,.2f}\n"
                msg += f"Overspend: ₹{overspend_amount:,.2f} ({overspend_percent:.1f}%)\n"
                msg += f"Latest expense: {instance.title} - ₹{instance.amount:,.2f}"
                
                service.send_message(service.default_number, msg)
                
    except Exception as e:
        print(f"Budget alert error: {e}")
