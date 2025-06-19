"""
Vital VoiceMaster Worker Instance
Handles voice channel operations using separate bot tokens
"""

import discord
from discord.ext import commands, tasks
import asyncio
import logging
import aioredis
from typing import Optional, Dict, List, Any
from datetime import datetime
import argparse
import sys
import json

# Custom exception for operation timeouts
class OperationTimeoutError(Exception):
    """Raised when an operation times out"""
    pass

class VoiceMasterWorker(commands.AutoShardedBot):
    def __init__(self, token: str, redis_url: str, worker_id: int):
        super().__init__(
            command_prefix="unused-",
            intents=discord.Intents(
                guilds=True,
                voice_states=True,
                members=True
            ),
            chunk_guilds_at_startup=False,
            heartbeat_timeout=150.0
        )
        
        self.token = token
        self.worker_id = worker_id
        self.redis_url = redis_url
        self.redis: Optional[aioredis.Redis] = None
        self.operation_locks: Dict[int, asyncio.Lock] = {}
        self.ready = asyncio.Event()
        self.operation_queue = asyncio.Queue()
        self.logger = logging.getLogger(f'voicemaster_worker_{worker_id}')
        self.stats = {
            'operations_processed': 0,
            'operations_failed': 0,
            'guilds_served': set(),
            'last_operation': None
        }
        
    async def setup_hook(self) -> None:
        """Set up the worker instance"""
        self.redis = aioredis.from_url(
            self.redis_url,
            encoding='utf-8',
            decode_responses=True
        )
        
        # Start background tasks
        self.process_queue_task = self.loop.create_task(self.process_operation_queue())
        self.heartbeat_task = self.loop.create_task(self.send_heartbeat())
        self.cleanup_task = self.loop.create_task(self.cleanup_old_operations())
        
    async def close(self) -> None:
        """Cleanup when shutting down"""
        if self.process_queue_task:
            self.process_queue_task.cancel()
        if self.heartbeat_task:
            self.heartbeat_task.cancel()
        if self.cleanup_task:
            self.cleanup_task.cancel()
        if self.redis:
            await self.redis.close()
        await super().close()

    async def on_ready(self):
        """Called when the worker is ready to process operations"""
        self.logger.info(f'Worker {self.worker_id} ready as {self.user} ({self.user.id})')
        self.ready.set()
        
        # Update initial status
        await self.update_status()

    async def send_heartbeat(self):
        """Send periodic heartbeat to Redis"""
        await self.wait_until_ready()
        while not self.is_closed():
            try:
                await self.update_status()
                await asyncio.sleep(5)
            except Exception as e:
                self.logger.error(f'Error in heartbeat: {e}')
                await asyncio.sleep(1)

    async def update_status(self):
        """Update worker status in Redis"""
        status = {
            'id': self.worker_id,
            'user_id': str(self.user.id),
            'username': str(self.user),
            'guilds': len(self.stats['guilds_served']),
            'operations_processed': self.stats['operations_processed'],
            'operations_failed': self.stats['operations_failed'],
            'last_operation': self.stats['last_operation'],
            'last_heartbeat': datetime.utcnow().isoformat()
        }
        
        await self.redis.hset(f'voicemaster:worker:{self.worker_id}', mapping=status)
        
    async def cleanup_old_operations(self):
        """Clean up old operation data"""
        await self.wait_until_ready()
        while not self.is_closed():
            try:
                # Get all operations for this worker
                operations = await self.redis.lrange(f'voicemaster:worker:{self.worker_id}:operations', 0, -1)
                
                for op_id in operations:
                    data = await self.redis.json().get(f'voicemaster:op:{op_id}')
                    if not data:
                        # Operation data missing, remove from queue
                        await self.redis.lrem(f'voicemaster:worker:{self.worker_id}:operations', 0, op_id)
                        continue
                        
                    created_at = datetime.fromisoformat(data['created_at'])
                    if (datetime.utcnow() - created_at).total_seconds() > 3600:  # 1 hour
                        # Operation too old, mark as failed and remove
                        data['status'] = 'failed'
                        data['error'] = 'Operation expired'
                        await self.redis.json().set(f'voicemaster:op:{op_id}', '.', data)
                        await self.redis.lrem(f'voicemaster:worker:{self.worker_id}:operations', 0, op_id)
                
                await asyncio.sleep(300)  # Run every 5 minutes
            except Exception as e:
                self.logger.error(f'Error in cleanup: {e}')
                await asyncio.sleep(60)

    async def process_operation_queue(self):
        """Process operations from the Redis queue"""
        await self.wait_until_ready()
        while not self.is_closed():
            try:
                # Get operation from Redis list
                operation = await self.redis.blpop(f'voicemaster:worker:{self.worker_id}:operations', timeout=1)
                if not operation:
                    continue
                    
                _, op_id = operation
                data = await self.redis.json().get(f'voicemaster:op:{op_id}')
                if not data:
                    continue

                guild_id = data.get('guild_id')
                if not guild_id:
                    continue

                # Get lock for this guild
                lock = self.operation_locks.setdefault(guild_id, asyncio.Lock())
                async with lock:
                    await self.handle_operation(data)
                    
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error(f'Error processing operation: {e}')
                await asyncio.sleep(1)

    async def handle_operation(self, data: Dict[str, Any]):
        """Handle different types of voice operations"""
        op_type = data.get('type')
        guild_id = data.get('guild_id')
        op_id = data.get('op_id')
        
        guild = self.get_guild(guild_id)
        if not guild:
            self.logger.error(f'Guild {guild_id} not found')
            await self._update_operation_status(op_id, 'failed', error='Guild not found')
            return

        try:
            self.stats['last_operation'] = datetime.utcnow().isoformat()
            self.stats['guilds_served'].add(guild_id)
            
            result = None
            if op_type == 'create_channel':
                result = await self._create_channel(guild, data)
            elif op_type == 'delete_channel':
                result = await self._delete_channel(guild, data)
            elif op_type == 'move_member':
                result = await self._move_member(guild, data)
            elif op_type == 'mass_move':
                result = await self._mass_move(guild, data)
                
            if result and result.get('status') == 'completed':
                self.stats['operations_processed'] += 1
            else:
                self.stats['operations_failed'] += 1
                
            await self.update_status()
            
        except Exception as e:
            self.logger.error(f'Error handling {op_type} operation: {e}')
            self.stats['operations_failed'] += 1
            await self.update_status()
            await self._update_operation_status(op_id, 'failed', error=str(e))

    async def _update_operation_status(self, op_id: str, status: str, **kwargs):
        """Update operation status in Redis"""
        data = {
            'status': status,
            'completed_at': datetime.utcnow().isoformat(),
            **kwargs
        }
        await self.redis.json().set(f'voicemaster:op:{op_id}', '.', data)

    async def _create_channel(self, guild: discord.Guild, data: Dict[str, Any]) -> Dict[str, Any]:
        """Create a voice channel"""
        try:
            category_id = data.get('category_id')
            category = guild.get_channel(category_id)
            if not category:
                raise ValueError(f'Category {category_id} not found')

            channel = await guild.create_voice_channel(
                name=data.get('name', 'New Channel'),
                category=category,
                bitrate=data.get('bitrate', 64000),
                user_limit=data.get('user_limit', 0),
                reason=f'VoiceMaster Worker {self.worker_id}: Creating channel'
            )

            return {
                'status': 'completed',
                'channel_id': channel.id,
                'completed_at': datetime.utcnow().isoformat()
            }

        except Exception as e:
            self.logger.error(f'Error creating channel: {e}')
            raise

    async def _delete_channel(self, guild: discord.Guild, data: Dict[str, Any]) -> Dict[str, Any]:
        """Delete a voice channel"""
        try:
            channel_id = data.get('channel_id')
            channel = guild.get_channel(channel_id)
            if channel:
                await channel.delete(reason=f'VoiceMaster Worker {self.worker_id}: Deleting empty channel')

            return {
                'status': 'completed',
                'completed_at': datetime.utcnow().isoformat()
            }

        except Exception as e:
            self.logger.error(f'Error deleting channel: {e}')
            raise

    async def _move_member(self, guild: discord.Guild, data: Dict[str, Any]) -> Dict[str, Any]:
        """Move a single member to a voice channel"""
        try:
            member_id = data.get('member_id')
            channel_id = data.get('channel_id')
            
            member = guild.get_member(member_id)
            channel = guild.get_channel(channel_id)
            
            if member and channel:
                await member.move_to(
                    channel,
                    reason=f'VoiceMaster Worker {self.worker_id}: Moving member'
                )

            return {
                'status': 'completed',
                'completed_at': datetime.utcnow().isoformat()
            }

        except Exception as e:
            self.logger.error(f'Error moving member: {e}')
            raise

    async def _mass_move(self, guild: discord.Guild, data: Dict[str, Any]) -> Dict[str, Any]:
        """Move multiple members to a voice channel"""
        try:
            member_ids = data.get('member_ids', [])
            channel_id = data.get('channel_id')
            channel = guild.get_channel(channel_id)
            
            if not channel:
                raise ValueError(f'Channel {channel_id} not found')

            moved = 0
            failed = 0
            
            for member_id in member_ids:
                try:
                    member = guild.get_member(member_id)
                    if member and member.voice:
                        await member.move_to(
                            channel,
                            reason=f'VoiceMaster Worker {self.worker_id}: Mass moving members'
                        )
                        moved += 1
                        await asyncio.sleep(0.5)  # Rate limit prevention
                except Exception:
                    failed += 1

            return {
                'status': 'completed',
                'moved_count': moved,
                'failed_count': failed,
                'completed_at': datetime.utcnow().isoformat()
            }

        except Exception as e:
            self.logger.error(f'Error in mass move: {e}')
            raise

def main():
    """Start the worker instance"""
    parser = argparse.ArgumentParser(description='Start a VoiceMaster worker instance')
    parser.add_argument('--token', required=True, help='Bot token')
    parser.add_argument('--redis-url', required=True, help='Redis URL')
    parser.add_argument('--worker-id', required=True, type=int, help='Worker ID')
    
    args = parser.parse_args()
    
    # Configure logging
    logging.basicConfig(
        level=logging.INFO,
        format=f'[Worker {args.worker_id}] %(levelname)s %(message)s'
    )
    
    # Start worker
    worker = VoiceMasterWorker(args.token, args.redis_url, args.worker_id)
    worker.run(args.token)

if __name__ == '__main__':
    main() 