from rest_framework import serializers
from .models import User,ChefStaff
from restaurant.models import Restaurant
import secrets
from django.core.mail import send_mail
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import transaction
from .utils import get_restaurant_owner_id

# jwt
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer


# create register serialixers 

class RegisterSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(required= True)
    password = serializers.CharField(write_only=True)
    image = serializers.ImageField(required=False, allow_null=True)

    class Meta:
        model = User
        fields = ['email','password','image']
    
    def create(self,validated_data):
        email = validated_data['email']
        password = validated_data['password']
        image = validated_data.get('image', None)
        user = User.objects.create_user(
            username=email,
            email=email,
            password=password,
            role='customer'
        )
        if image:
            user.image = image
            user.save()
        return user
    


class RestaurantSerializer(serializers.ModelSerializer):
    image = serializers.SerializerMethodField()

    class Meta:
        model = Restaurant
        fields = [
            'id',
            'resturent_name',
            'location',
            'region',
            'currency',
            'timezone',
            'country_code',
            'default_payment_provider',
            'phone_number',
            'package',
            'image',
        ]

    def get_image(self, obj):
        try:
            if obj.image:
                request = self.context.get('request')
                if request:
                    return request.build_absolute_uri(obj.image.url)
                return obj.image.url
        except Exception:
            return None
        return None


class UserWithRestaurantSerializer(serializers.ModelSerializer):
    restaurants = serializers.SerializerMethodField()
    owner_id = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name', 'role', 'image', 'restaurants','owner_id']


    def get_owner_id(self, obj):
        return get_restaurant_owner_id(obj)

    def get_restaurants(self, obj):
        def get_subscription_info(restaurant):
            try:
                # Try to get an active subscription
                active_subscription = restaurant.subscriptions.filter(is_active=True).order_by('-current_period_end').first()
                if active_subscription:
                    return {
                        'package_name': active_subscription.package_name,
                        'current_period_end': active_subscription.current_period_end,
                        'status': active_subscription.status,
                    }

                # Fallback to the latest subscription (inactive or expired)
                latest_subscription = restaurant.subscriptions.order_by('-current_period_end').first()
                if latest_subscription:
                    return {
                        'package_name': latest_subscription.package_name,
                        'current_period_end': latest_subscription.current_period_end,
                        'status': latest_subscription.status,
                    }
            except Exception:
                pass

            # No subscription available
            return {
                'package_name': None,
                'current_period_end': None,
                'status': None,
            }

        unique_restaurants = []
        seen = set()

        try:
            # 1. Owned restaurants
            if hasattr(obj, 'restaurants'):
                owned = obj.restaurants.all()
                owned_data = RestaurantSerializer(owned, many=True, context=self.context).data
                for r in owned_data:
                    try:
                        if r['id'] not in seen:
                            restaurant_obj = owned.get(id=r['id'])
                            r['source'] = 'owner'
                            r['table_name'] = None
                            r['device_id'] = None
                            r['subscription'] = get_subscription_info(restaurant_obj)
                            unique_restaurants.append(r)
                            seen.add(r['id'])
                    except Exception:
                        continue
        except Exception:
            pass

        try:
            # 2. Staff restaurants
            if hasattr(obj, 'staff_roles'):
                staff_links = obj.staff_roles.all()
                staff_restaurants = Restaurant.objects.filter(chefstaffs__in=staff_links)
                if staff_restaurants.exists():
                    staff_data = RestaurantSerializer(staff_restaurants, many=True, context=self.context).data
                    for r in staff_data:
                        try:
                            if r['id'] not in seen:
                                restaurant_obj = staff_restaurants.get(id=r['id'])
                                r['source'] = 'staff'
                                r['table_name'] = None
                                r['device_id'] = None
                                r['subscription'] = get_subscription_info(restaurant_obj)
                                unique_restaurants.append(r)
                                seen.add(r['id'])
                        except Exception:
                            continue
        except Exception:
            pass

        try:
            # 3. Device-linked restaurants
            if hasattr(obj, 'devices'):
                device_links = obj.devices.select_related('restaurant').all()
                for device in device_links:
                    try:
                        rest = device.restaurant
                        if rest is None:  # Skip devices without restaurants
                            continue
                        
                        if rest.id not in seen:
                             # Serializing single object manually to avoid crashing whole list
                            rest_data = RestaurantSerializer(rest, context=self.context).data
                            rest_data['source'] = 'device'
                            rest_data['table_name'] = device.table_name
                            rest_data['device_id'] = device.id
                            rest_data['subscription'] = get_subscription_info(rest)
                            unique_restaurants.append(rest_data)
                            seen.add(rest.id)
                    except Exception:
                        continue
        except Exception:
            pass

        return unique_restaurants






class ChefStaffSerializer(serializers.Serializer):
    class Meta:
        model = User
        fields = ['username', 'email', 'password', 'resturent_name','action','generate']




TEAM_ROLES = [('chef', 'Chef'), ('staff', 'Staff'), ('manager', 'Manager'), ('bartender', 'Bartender'), ('cashier', 'Cashier')]


def validate_bartender_assignment(restaurant, role, user=None):
    if role != 'bartender' and (user is None or user.role != 'bartender'):
        return
    if role == 'bartender' and not restaurant.has_bar:
        raise serializers.ValidationError({'role': 'Enable the Bar before assigning a bartender.'})
    if user and (user.role in {'admin', 'owner'} or user.is_staff or user.is_superuser or user.restaurants.exists()
                 or user.staff_roles.exclude(restaurant=restaurant).exists()):
        raise serializers.ValidationError({'role': 'Use a bartender account dedicated to this restaurant.'})


class ChefStaffCreateSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(write_only=True)
    username = serializers.CharField(write_only=True)
    first_name = serializers.CharField(write_only=True, required=False) # Add first_name
    last_name = serializers.CharField(write_only=True, required=False) # Add last_name
    password = serializers.CharField(write_only=True, required=False) # Add password field
    role = serializers.ChoiceField(choices=TEAM_ROLES, write_only=True)
    passcode = serializers.RegexField(r'^[0-9]{6,10}$', required=False, write_only=True)
    image = serializers.ImageField(write_only=True, required=False)

    class Meta:
        model = ChefStaff
        fields = ['email', 'username', 'first_name', 'last_name', 'password', 'role', 'action', 'generate','image', 'passcode']

    def validate(self, data):
        if data['role'] == 'cashier':
            if not data.get('passcode'):
                raise serializers.ValidationError({'passcode': 'Enter a 6–10 digit till passcode.'})
            password = data.get('password', '')
            if not 8 <= len(password) <= 200 or password == data['passcode']:
                raise serializers.ValidationError({'password': 'Use an 8–200 character sign-in password distinct from the till passcode.'})
        return data

    def create(self, validated_data):
        from django.db import transaction
        
        request = self.context.get('request')
        user = request.user

        # Logic to determine restaurant
        restaurant = validated_data.pop('restaurant', None)
        
        if not restaurant and user.role == 'owner':
            restaurant = user.restaurants.first()
            
        if not restaurant and getattr(user, 'role', None) in ['chef', 'staff', 'manager']:
             employment = ChefStaff.objects.filter(user=user).exclude(action='hold').first()
             if employment:
                 restaurant = employment.restaurant

        if not restaurant:
             raise serializers.ValidationError("You do not have a valid restaurant association.")

        email = validated_data.pop('email')
        username = validated_data.pop('username', email) # Default to email if not provided
        first_name = validated_data.pop('first_name', '')
        last_name = validated_data.pop('last_name', '')
        role = validated_data.pop('role')
        image = validated_data.pop('image', None)
        password = validated_data.pop('password', None) # Get password if provided
        passcode = validated_data.pop('passcode', None)

        # Check if user already exists
        existing_user = User.objects.filter(email=email).first()
        if existing_user and ('cashier' in {role, existing_user.role}):
            raise serializers.ValidationError({'email': 'Use a new email for a dedicated cashier account.'})
        validate_bartender_assignment(restaurant, role, existing_user)
        is_new_user = False

        if existing_user:
            # Check if already linked to THIS restaurant
            if ChefStaff.objects.filter(user=existing_user, restaurant=restaurant).exists():
                 raise serializers.ValidationError({"email": "This user is already a member of your team."})
            
            # Use the existing user
            new_user = existing_user
        else:
            # Check username uniqueness for NEW users only
            if User.objects.filter(username=username).exists():
                 raise serializers.ValidationError({"username": "This username is already taken. Please choose another."})
            
            if not password:
                password = secrets.token_urlsafe(10)
                
            is_new_user = True
            new_user = User.objects.create_user(
                email=email,
                username=username,
                password=password,
                role=role,
                image=image
            )

        with transaction.atomic():
            # Update fields for existing user too? 
            # Ideally yes, update name/role if they are being added as staff
            if first_name:
                new_user.first_name = first_name
            if last_name:
                new_user.last_name = last_name
            # If existing user was 'customer', upgrade them to staff/chef? 
            # Yes, if they are being added to a team, their role should reflect that context or at least be compatible.
            # But changing global role might affect other associations. 
            # For now, let's update it to ensure they have dashboard access.
            if role:
                 new_user.role = role
                 
            new_user.save()

            staff_member = ChefStaff.objects.create(
                user=new_user,
                restaurant=restaurant,
                action='active',
                till_passcode=make_password(passcode) if role == 'cashier' else '',
                **{k: v for k, v in validated_data.items() if k != 'action'}
            )

        # Send email only if it's a new user OR if we want to notify them they've been added
        if is_new_user and role != 'cashier':
            try:
                send_mail(
                    subject='Your account has been created',
                    message=f"Hello {username},\n\nYour account has been created.\nEmail: {email}\nPassword: {password}\n\nPlease login and change your password.",
                    from_email=settings.EMAIL_HOST_USER,
                    recipient_list=[email],
                    fail_silently=False,
                )
            except Exception as e:
                print(f"Failed to send email: {e}")
        else:
            # Maybe send a "You've been added to X" email?
            # Optional, for now let's just skip to avoid spam or confusion if they already know.
            pass

        return staff_member
    def to_representation(self, instance):
        return ChefStaffDetailSerializer(instance, context=self.context).data
    



class ChefStaffDetailSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source='user.email')
    username = serializers.CharField(source='user.username')
    role = serializers.ChoiceField(choices=TEAM_ROLES, source='user.role')
    passcode = serializers.RegexField(r'^[0-9]{6,10}$', required=False, write_only=True)
    first_name = serializers.CharField(source='user.first_name', required=False)
    last_name = serializers.CharField(source='user.last_name', required=False)
    restaurant = serializers.CharField(source='restaurant.resturent_name', read_only=True)
    image = serializers.ImageField(source='user.image', read_only=True)
    class Meta:
        model = ChefStaff
        fields = ['id', 'email', 'username', 'role', 'first_name', 'last_name', 'action', 'generate', 'created_at', 'updated_time','restaurant','image', 'passcode']

    @transaction.atomic
    def update(self, instance, validated_data):
        # update user fields
        instance = ChefStaff.objects.select_for_update().get(pk=instance.pk)
        user_data = validated_data.pop('user', {})
        passcode = validated_data.pop('passcode', None)
        role = user_data.get('role', instance.user.role)
        if role != instance.user.role and 'cashier' in {role, instance.user.role}:
            raise serializers.ValidationError({'role': 'Use a dedicated cashier account.'})
        if passcode:
            if role != 'cashier' or instance.user.check_password(passcode):
                raise serializers.ValidationError({'passcode': 'Use a till passcode distinct from the cashier sign-in password.'})
            instance.till_passcode = make_password(passcode)
            instance.till_failed_attempts = 0
            instance.till_locked_until = None
        if user_data:
            validate_bartender_assignment(instance.restaurant, user_data.get('role', instance.user.role), instance.user)
            for attr, value in user_data.items():
                setattr(instance.user, attr, value)
            instance.user.save()

        # update chefstaff fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        return instance
    


class SendOTPSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        if not User.objects.filter(email=value).exists():
            raise serializers.ValidationError("User with this email does not exist.")
        return value
    

class VerifyOTPSerializer(serializers.Serializer):
    email = serializers.EmailField()
    otp = serializers.CharField(max_length=4)



class ResetPasswordSerializer(serializers.Serializer):
    new_password = serializers.CharField(write_only=True, min_length=4)
    confirm_password = serializers.CharField(write_only=True, min_length=4)

    def validate(self, attrs):
        if attrs['new_password'] != attrs['confirm_password']:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        return attrs
    


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'email', 'username', 'role']
        # Roles are granted by owners and Super Admins, never by the account itself.
        read_only_fields = ['role']
