# HomeSessionApi 500 Error Fix - Technical Plan

## Problem Analysis

The `homeSessionApi` function in `chat_bot/views.py` (lines 1395-1578) is experiencing 500 errors in production but works locally. Based on analysis, the root causes are:

### 1. Redis Connection Issues
- **Problem**: Azure Redis Cache connection failures without proper error handling
- **Location**: Lines using `redis_get`, `redis_set`, `redis_delete` operations
- **Impact**: Unhandled Redis exceptions cause 500 errors

### 2. JWT Authentication Failures
- **Problem**: Token extraction and validation failures without proper HTTP responses
- **Location**: Lines 1400-1420 (JWT token processing)
- **Impact**: Authentication errors return 500 instead of 401/403

### 3. External API Call Failures
- **Problem**: Multiple API calls without timeout/retry logic or error handling
- **Location**: 
  - `get_auth_maximEyes_credentials()` calls
  - `authenticate_practice()` calls  
  - `get_bot_theme()` calls
- **Impact**: Network timeouts or API failures cause 500 errors

### 4. Missing Error Response Handling
- **Problem**: Exceptions caught but no HTTP responses returned
- **Location**: Multiple try/catch blocks throughout function
- **Impact**: Function continues execution after errors or returns None

## Solution Architecture

### Phase 1: Enhanced Error Handling Framework

#### 1.1 Redis Connection Health Check
```python
def check_redis_health():
    """Test Redis connection and return status"""
    try:
        from chat_bot.redis_client import redis_client
        redis_client.ping()
        return True, "Redis connection healthy"
    except Exception as e:
        return False, f"Redis connection failed: {str(e)}"
```

#### 1.2 Safe Redis Operations
```python
def safe_redis_get(key, default=None):
    """Safely get Redis value with fallback"""
    try:
        from chat_bot.redis_session import redis_get
        return redis_get(key)
    except Exception as e:
        logger.error(f"Redis GET failed for key {key}: {str(e)}")
        return default

def safe_redis_set(key, value, timeout=None):
    """Safely set Redis value with error handling"""
    try:
        from chat_bot.redis_session import redis_set
        return redis_set(key, value, timeout)
    except Exception as e:
        logger.error(f"Redis SET failed for key {key}: {str(e)}")
        return False
```

#### 1.3 JWT Authentication Helper
```python
def extract_visitor_id_from_token(request):
    """Safely extract visitor_id from JWT token"""
    try:
        auth_header = request.META.get('HTTP_AUTHORIZATION')
        if not auth_header or not auth_header.startswith('Bearer '):
            return None, "Missing or invalid Authorization header"
        
        token = auth_header.split(' ')[1]
        from rest_framework_simplejwt.tokens import UntypedToken
        from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
        
        try:
            UntypedToken(token)
            decoded_token = jwt.decode(token, options={"verify_signature": False})
            visitor_id = decoded_token.get('visitor_id')
            
            if not visitor_id:
                return None, "visitor_id not found in token"
                
            return visitor_id, None
            
        except (InvalidToken, TokenError) as e:
            return None, f"Invalid token: {str(e)}"
            
    except Exception as e:
        return None, f"Token extraction failed: {str(e)}"
```

#### 1.4 Safe API Call Wrapper
```python
def safe_api_call(func, *args, **kwargs):
    """Wrapper for external API calls with timeout and retry"""
    import time
    max_retries = 3
    timeout = 30
    
    for attempt in range(max_retries):
        try:
            # Set timeout for the API call
            result = func(*args, **kwargs)
            return result, None
        except requests.exceptions.Timeout:
            error_msg = f"API call timeout (attempt {attempt + 1}/{max_retries})"
            logger.warning(error_msg)
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)  # Exponential backoff
            else:
                return None, "API call timed out after retries"
        except Exception as e:
            error_msg = f"API call failed: {str(e)}"
            logger.error(error_msg)
            return None, error_msg
```

### Phase 2: Enhanced HomeSessionApi Implementation

#### 2.1 Function Structure
```python
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def homeSessionApi_fixed(request):
    """
    Enhanced homeSessionApi with comprehensive error handling
    Returns proper HTTP status codes for all error conditions
    """
    
    # Step 1: Health Checks
    redis_healthy, redis_msg = check_redis_health()
    if not redis_healthy:
        logger.error(f"Redis health check failed: {redis_msg}")
        return Response({
            'error': 'Service temporarily unavailable',
            'details': 'Database connection issue'
        }, status=503)
    
    # Step 2: JWT Authentication
    visitor_id, auth_error = extract_visitor_id_from_token(request)
    if auth_error:
        logger.warning(f"Authentication failed: {auth_error}")
        return Response({
            'error': 'Authentication failed',
            'details': auth_error
        }, status=401)
    
    # Step 3: Session Management with Fallbacks
    # ... (detailed implementation)
    
    # Step 4: External API Calls with Error Handling
    # ... (detailed implementation)
    
    # Step 5: Response Construction
    # ... (detailed implementation)
```

#### 2.2 Error Response Standards
```python
# Authentication Errors (401)
return Response({
    'error': 'Authentication failed',
    'details': 'Invalid or missing token'
}, status=401)

# Service Unavailable (503)
return Response({
    'error': 'Service temporarily unavailable',
    'details': 'External service connection failed'
}, status=503)

# Internal Server Error (500) - Only for unexpected errors
return Response({
    'error': 'Internal server error',
    'details': 'An unexpected error occurred'
}, status=500)
```

### Phase 3: Logging and Monitoring Enhancement

#### 3.1 Structured Logging
```python
import logging
import json

def log_api_call(visitor_id, action, status, details=None):
    """Structured logging for API calls"""
    log_data = {
        'visitor_id': visitor_id,
        'action': action,
        'status': status,
        'timestamp': datetime.now().isoformat(),
        'details': details
    }
    logger.info(f"HomeSessionApi: {json.dumps(log_data)}")
```

#### 3.2 Performance Monitoring
```python
import time

def monitor_performance(func):
    """Decorator to monitor function performance"""
    def wrapper(*args, **kwargs):
        start_time = time.time()
        try:
            result = func(*args, **kwargs)
            duration = time.time() - start_time
            logger.info(f"Function {func.__name__} completed in {duration:.2f}s")
            return result
        except Exception as e:
            duration = time.time() - start_time
            logger.error(f"Function {func.__name__} failed after {duration:.2f}s: {str(e)}")
            raise
    return wrapper
```

## Implementation Plan

### Step 1: Create Helper Functions
- Create `chat_bot/utils/api_helpers.py` with all helper functions
- Add Redis health check and safe operations
- Add JWT authentication helper
- Add API call wrapper with retry logic

### Step 2: Create Enhanced HomeSessionApi
- Create new function `homeSessionApi_fixed` in `chat_bot/views.py`
- Implement comprehensive error handling
- Add structured logging throughout
- Test locally with various error conditions

### Step 3: Update URL Configuration
- Add new endpoint for testing: `/api/home-session-fixed/`
- Keep original endpoint for rollback capability
- Update frontend to use new endpoint

### Step 4: Testing Strategy
- Test Redis connection failures
- Test JWT authentication edge cases
- Test external API timeouts
- Test with invalid tokens
- Load testing with concurrent requests

### Step 5: Deployment and Monitoring
- Deploy to staging environment first
- Monitor logs for error patterns
- Gradual rollout to production
- Set up alerts for 500 errors

## Configuration Requirements

### IIS Configuration
```xml
<!-- web.config updates needed -->
<system.webServer>
    <httpErrors errorMode="Detailed" />
    <modules>
        <add name="PythonHandler" path="*" verb="*" modules="FastCgiModule" 
             scriptProcessor="C:\Python39\python.exe|C:\inetpub\wwwroot\Patient_facing_chatbot\wfastcgi.py" 
             resourceType="Unspecified" requireAccess="Script" />
    </modules>
</system.webServer>
```

### Redis Configuration Validation
```python
# Validate Redis settings in settings.py
CACHES = {
    'default': {
        'BACKEND': 'django_redis.cache.RedisCache',
        'LOCATION': 'redis://DMTRedis.redis.cache.windows.net:6380/1',
        'OPTIONS': {
            'CLIENT_CLASS': 'django_redis.client.DefaultClient',
            'CONNECTION_POOL_KWARGS': {
                'ssl_cert_reqs': None,
                'retry_on_timeout': True,
                'socket_connect_timeout': 30,
                'socket_timeout': 30,
            }
        }
    }
}
```

## Success Metrics

1. **Error Rate Reduction**: 500 errors reduced to < 1%
2. **Response Time**: API response time < 2 seconds
3. **Availability**: 99.9% uptime for the endpoint
4. **Error Visibility**: All errors properly logged with context

## Rollback Plan

1. Keep original `homeSessionApi` function intact
2. Use feature flag to switch between implementations
3. Monitor error rates and switch back if needed
4. Database/Redis state remains unchanged

## Next Steps

1. **Immediate**: Create helper functions and enhanced API implementation
2. **Testing**: Comprehensive testing in staging environment
3. **Deployment**: Gradual rollout with monitoring
4. **Optimization**: Performance tuning based on production metrics

This plan addresses all identified issues while maintaining backward compatibility and providing clear rollback options.