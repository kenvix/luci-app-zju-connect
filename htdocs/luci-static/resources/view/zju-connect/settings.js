'use strict';
'require view';
'require form';
'require rpc';
'require ui';
'require poll';
'require uci';
'require zju-connect.i18n as zcI18n';

function tr(message) { return zcI18n.translate(message); }

var api = {};
['schema', 'status', 'logs', 'captcha', 'validate', 'auth_info', 'trust_device', 'untrust_device'].forEach(function(name) {
	api[name] = rpc.declare({ object: 'zju-connect', method: name, expect: {} });
});
api.control = rpc.declare({ object: 'zju-connect', method: 'control', params: ['action'], expect: {} });
api.respond = rpc.declare({ object: 'zju-connect', method: 'respond', params: ['value'], expect: {} });

function checked(result) {
	if (result.error)
		throw new Error(result.error);
	return result;
}

function notifyError(error) {
	ui.addNotification(null, E('p', {}, error.message || String(error)), 'error');
}

function button(title, action, style) {
	return E('button', { 'class': 'btn ' + (style || 'cbi-button-action'), 'type': 'button',
		'click': ui.createHandlerFn(null, function(ev) {
			ev.currentTarget.disabled = true;
			return Promise.resolve().then(action).catch(notifyError).finally(function() {
				ev.currentTarget.disabled = false;
			});
		}) }, title);
}

return view.extend({
	load: function() {
		return Promise.all([api.schema().then(checked), api.status().then(checked), uci.load('zju-connect')]);
	},

	render: function(data) {
		var options = data[0], initialStatus = data[1];
		var m = new form.Map('zju-connect', tr('ZJU Connect'),
			tr('Native EasyConnect and aTrust client. Custom routing mode uses only your IPv4 networks and keeps the existing system DNS and default route.'));
		var s = m.section(form.NamedSection, 'main', 'client');
		var tabs = {
			connection: tr('Connection'), authentication: tr('Authentication'), routing: tr('Routing'),
			proxy: tr('Proxy'), tunnel: tr('Tunnel'), dns: tr('DNS'),
			easyconnect: tr('EasyConnect'), advanced: tr('Advanced'), diagnostics: tr('Diagnostics')
		};
		Object.keys(tabs).forEach(function(tab) { s.tab(tab, tabs[tab]); });
		[
			['retry_interval', 'Retry interval (seconds)', '30', 'and(uinteger,range(1,3600))', 'Wait this long after the client exits before restarting it.'],
			['max_failures', 'Maximum failed attempts', '3', 'and(uinteger,range(0,1000))', '0 retries indefinitely. Reaching the limit stops automatic retries until the service is started again.'],
			['failure_reset_after', 'Reset failures after stable operation (seconds)', '300', 'and(uinteger,range(0,86400))', 'Reset the failure counter after the TUN interface stays ready for this long. 0 disables the reset.']
		].forEach(function(field) {
			var option = s.taboption('advanced', form.Value, field[0], tr(field[1]));
			option.default = field[2]; option.datatype = field[3]; option.rmempty = false;
			option.description = tr(field[4]);
		});
		var o = s.taboption('connection', form.Flag, 'enabled', tr('Enable client'));
		o.rmempty = false;
		o.default = '0';
		o = s.taboption('routing', form.ListValue, 'routing_mode', tr('Routing mode'));
		o.value('custom', tr('Custom IPv4 networks only'));
		o.value('proxy', tr('Proxy listeners only'));
		o.value('upstream', tr('Advanced upstream settings'));
		o.default = 'custom';
		o.rmempty = false;
		o.description = tr('Custom mode forces TUN on and disables server routes, built-in ZJU routes, VPN DNS, DNS hijacking and Fake IP. Server resource authorization still applies. Advanced mode can alter system routes.');
		o = s.taboption('routing', form.DynamicList, 'networks', tr('VPN destination networks'));
		o.datatype = 'cidr4';
		o.depends('routing_mode', 'custom');
		o.description = tr('IPv4 CIDR, for example 10.20.0.0/16. Default routes and special-use ranges are rejected. Upstream TUN does not support IPv6.');
		o = s.taboption('routing', form.DynamicList, 'bypass_networks', tr('Direct destination networks'));
		o.datatype = 'cidr4';
		o.depends('routing_mode', 'custom');
		o.description = tr('Exceptions that use existing routing. Add VPN transport nodes here if their addresses overlap a VPN destination network. The VPN server IPv4 addresses are exempted automatically.');
		o = s.taboption('routing', form.DynamicList, 'lan_devices', tr('LAN devices permitted to forward'));
		o.depends('routing_mode', 'custom');
		o.description = tr('Linux device names, for example br-lan. Empty permits no new forwarded LAN connections; router-originated traffic is unaffected.');
		o = s.taboption('routing', form.Flag, 'kill_switch', tr('Block destination networks when VPN is unavailable'));
		o.default = '1'; o.rmempty = false; o.depends('routing_mode', 'custom');
		o.description = tr('Protection remains after Stop while the client configuration is enabled. Disable the client and Save & Apply to remove it.');
		o = s.taboption('routing', form.Flag, 'masquerade', tr('Masquerade traffic through TUN'));
		o.default = '1'; o.rmempty = false; o.depends('routing_mode', 'custom');

		var forced = ['tun_mode', 'tcp_tunnel_mode', 'add_route', 'disable_zju_config',
			'disable_remote_dns', 'secondary_dns_server', 'remote_dns_server', 'dns_hijack', 'fake_ip', 'dns_server_bind'];
		options.fields.forEach(function(field) {
			var type = field.type === 'boolean' ? form.Flag : field.type === 'list' ? form.DynamicList :
				field.type === 'choice' && !field.custom ? form.ListValue : form.Value;
			var option = s.taboption(field.tab, type, field.name, tr(field.label));
			option.optional = !field.required && !(field.type === 'choice' && !field.custom) && !(field.type === 'integer' && field.default != null);
			option.rmempty = field.type === 'integer' && field.default == null;
			if (field.default != null)
				option.default = field.type === 'boolean' ? (field.default ? '1' : '0') : String(field.default);
			if (field.type === 'boolean' && field.default == null)
				option.default = '0';
			option.password = !!field.secret;
			if (field.datatype === 'absolute_path') {
				option.validate = function(section, value) {
					return !value || value.charAt(0) === '/' ? true : tr('Enter an absolute path.');
				};
			} else if (field.datatype) option.datatype = field.datatype;
			if (field.required) option.optional = false;
			if (field.description) option.description = tr(field.description);
			(field.choices || []).forEach(function(value) { option.value(value); });
			var dependencies = {};
			if (field.protocol) dependencies.protocol = field.protocol;
			if (forced.indexOf(field.name) >= 0) {
				// These settings are deliberately hidden when the policy presets override them.
				option.depends(Object.assign({}, dependencies, {routing_mode: 'upstream'}));
				if (['disable_remote_dns', 'secondary_dns_server', 'remote_dns_server', 'disable_zju_config'].indexOf(field.name) >= 0)
					option.depends(Object.assign({}, dependencies, {routing_mode: 'proxy'}));
			}
			else if (field.protocol) option.depends(dependencies);
		});

		var forwards = s.taboption('proxy', form.SectionValue, '_forwards', form.GridSection, 'forward', tr('Port forwarding')).subsection;
		forwards.anonymous = true; forwards.addremove = true; forwards.sortable = true;
		o = forwards.option(form.Flag, 'enabled', tr('Enable')); o.default = '1'; o.rmempty = false;
		o = forwards.option(form.ListValue, 'network_type', tr('Protocol')); o.value('tcp', 'TCP'); o.value('udp', 'UDP'); o.default = 'tcp';
		o = forwards.option(form.Value, 'bind_address', tr('Listen address')); o.placeholder = '127.0.0.1:9898'; o.rmempty = false;
		o = forwards.option(form.Value, 'remote_address', tr('Destination address')); o.placeholder = '10.20.0.10:80'; o.rmempty = false;
		var dns = s.taboption('dns', form.SectionValue, '_dns_entries', form.GridSection, 'dns', tr('Static DNS entries')).subsection;
		dns.anonymous = true; dns.addremove = true;
		o = dns.option(form.Flag, 'enabled', tr('Enable')); o.default = '1'; o.rmempty = false;
		o = dns.option(form.Value, 'host_name', tr('Hostname')); o.datatype = 'hostname'; o.rmempty = false;
		o = dns.option(form.Value, 'ip', tr('IP address')); o.datatype = 'ipaddr'; o.rmempty = false;

		var processValue = E('span'), tunnelValue = E('span'), bootValue = E('span');
		var stateDot = E('i', {'class':'zc-dot'}), errorNode = E('div', {'class':'zc-error', 'style':'display:none'});
		var versionNode = E('span');
		var logsNode = E('textarea', { 'readonly': '', 'class':'zc-log', 'aria-label':tr('Client log') });
		var actionOutput = E('pre', { 'class':'zc-output' });
		var authInput = E('input', { 'type': 'password', 'autocomplete': 'off',
			'placeholder': tr('Code, callback URL, or captcha JSON') });
		var coords = [], currentImage = '', captchaExpiresAt = 0;
		var coordText = E('span');
		var captchaNotice = E('p', {'class':'zc-note'});
		var captchaImage = E('img', { 'class':'zc-captcha', 'style':'display:none',
			'click': function(ev) {
				var image = ev.currentTarget, rect = image.getBoundingClientRect();
				coords.push([Math.round((ev.clientX - rect.left) * image.naturalWidth / rect.width),
					Math.round((ev.clientY - rect.top) * image.naturalHeight / rect.height)]);
				coordText.textContent = JSON.stringify(coords);
			} });
		function sendResponse(value) {
			if (coords.length && captchaExpiresAt && Date.now() >= captchaExpiresAt)
				throw new Error(tr('Captcha expired. Reconnect to obtain a new image.'));
			if (!value.trim() && coords.length)
				value = JSON.stringify({coordinates: coords, width: captchaImage.naturalWidth, height: captchaImage.naturalHeight});
			if (!value.trim())
				throw new Error(tr('Enter an authentication response or select captcha points.'));
			return api.respond(value).then(checked).then(function() {
				authInput.value = ''; coords = []; coordText.textContent = '';
				ui.addNotification(null, E('p', {}, tr('Authentication response submitted.')), 'info');
			});
		}
		function update() {
			return Promise.all([api.status(), api.logs(), api.captcha()]).then(function(values) {
				var state = checked(values[0]), caps = state.capabilities || {};
				processValue.textContent = state.running ? tr('Running') : tr('Stopped');
				stateDot.className = 'zc-dot' + (state.running ? ' is-online' : '');
				tunnelValue.textContent = state.interface_ready ? tr('Ready') : tr('Unavailable');
				bootValue.textContent = state.boot_enabled && state.client_enabled ? tr('Enabled') : tr('Disabled');
				versionNode.textContent = caps.installed ? caps.version : tr('Binary not installed');
				errorNode.textContent = state.error ? tr(state.error) : '';
				errorNode.style.display = state.error ? '' : 'none';
				logsNode.value = checked(values[1]).lines ? values[1].lines.join('\n') : '';
				var captcha = checked(values[2]), image = captcha.image || '';
				captchaExpiresAt = image && captcha.expires_in != null ? Date.now() + captcha.expires_in * 1000 : 0;
				captchaNotice.textContent = !image ? '' : captcha.expired ? tr('Captcha expired. Reconnect to obtain a new image.') :
					tr('Captcha expires in %s seconds.').replace('%s', captcha.expires_in);
				if (image !== currentImage) {
					currentImage = image; coords = []; coordText.textContent = '';
					if (image) captchaImage.src = image;
					captchaImage.style.display = image ? '' : 'none';
				}
			}).catch(notifyError);
		}
		function operation(name) {
			return function() {
				return api[name]().then(checked).then(function(result) {
					actionOutput.textContent = result.output || JSON.stringify(result, null, 2);
					if (result.ok === false) throw new Error(tr('The operation failed; see the result below.'));
				});
			};
		}
		var capabilities = initialStatus.capabilities || {};
		var flags = capabilities.flags || [];
		var auxiliary = [button(tr('Validate saved configuration'), operation('validate'))];
		[['auth-info', 'auth_info', tr('Discover authentication methods')],
		 ['trust-device', 'trust_device', tr('Trust this device')],
		 ['untrust-device', 'untrust_device', tr('Revoke device trust')]].forEach(function(item) {
			if (flags.indexOf(item[0]) >= 0) auxiliary.push(button(item[2], operation(item[1])));
		});
		var controls = E('div', {'class':'zc-actions'}, ['start', 'stop', 'restart'].map(function(action) {
			return button(tr({start:'Start',stop:'Stop',restart:'Restart'}[action]),
				function() { return api.control(action).then(checked).then(update); }, action === 'start' ? 'zc-primary' : '');
		}));
		var header = E('div', {'class':'zc-heading'}, [
			E('div', {}, [E('span', {'class':'zc-heading-label'}, 'VPN CLIENT'), E('h2', {}, 'ZJU Connect'),
				E('p', {}, tr('Your networks. Your routing rules.'))]), controls
		]);
		function statusItem(label, content) {
			return E('div', {'class':'zc-status-item'}, [E('span', {'class':'zc-status-label'}, label),
				E('span', {'class':'zc-status-value'}, content)]);
		}
		var statusBar = E('div', {'class':'zc-status'}, [
			statusItem(tr('Process'), [stateDot, processValue]), statusItem(tr('TUN interface'), tunnelValue),
			statusItem(tr('Init script enabled'), bootValue)
		]);
		var authPanel = E('div', {}, [
			E('p', {'class':'zc-note'}, tr('Enter the code or callback URL requested in the client log. Click captcha points in order, or enter the text shown in the image.')),
			captchaImage, captchaNotice, E('p', {}, [coordText]),
			E('div', {'class':'zc-auth-row'}, [authInput, button(tr('Submit response'), function() { return sendResponse(authInput.value); }, 'zc-primary')]),
			E('div', {'class':'zc-actions', 'style':'margin-top:10px'}, [button(tr('Submit selected points'), function() {
				if (!coords.length) throw new Error(tr('Select captcha points first.'));
				return sendResponse(JSON.stringify({coordinates: coords, width: captchaImage.naturalWidth, height: captchaImage.naturalHeight}));
			}), button(tr('Clear points'), function() { coords = []; coordText.textContent = ''; })])
		]);
		o = s.taboption('authentication', form.DummyValue, '_interactive', tr('Interactive authentication'));
		o.rawhtml = true; o.renderWidget = function() { return authPanel; };
		o = s.taboption('diagnostics', form.DummyValue, '_tools', tr('Tools'));
		o.rawhtml = true; o.renderWidget = function() {
			return E('div', {}, [E('div', {'class':'zc-actions'}, auxiliary), actionOutput,
				E('p', {'class':'zc-note', 'style':'margin-top:12px'}, tr('Service controls use saved settings. Save & Apply before connecting.')),
				E('div', {'class':'zc-actions'}, ['enable', 'disable'].map(function(action) {
					return button(tr(action === 'enable' ? 'Enable init script' : 'Disable init script'),
						function() { return api.control(action).then(checked).then(update); });
				}))]);
		};
		var logPanel = E('details', {}, [E('summary', {}, tr('Client log')),
			E('div', {'class':'zc-detail-body'}, [logsNode])]);
		return m.render().then(function(node) {
			poll.add(update, 5);
			return update().then(function() { return E('div', {'class':'zc-app'}, [
				E('link', {rel:'stylesheet',href:L.resource('zju-connect/app.css') + '?v=2'}),
				header, statusBar, errorNode, E('div', {'class':'zc-config'}, [node]), logPanel,
				E('div', {'class':'zc-footer'}, [E('span', {}, tr('Custom mode keeps system DNS and the default route unchanged.')), versionNode])]); });
		});
	}
});
